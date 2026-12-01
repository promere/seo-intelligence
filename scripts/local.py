"""Native Windows setup, process supervision, and database operations."""

import argparse
import asyncio
from contextlib import ExitStack, closing, contextmanager
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import os
import secrets
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from urllib.request import urlopen

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
ENV_FILE = ROOT / ".env"
DEMO = os.environ.get("SEO_DEMO") == "1"
if DEMO:
    os.environ.update(DATABASE_URL=f"sqlite+aiosqlite:///{(ROOT / 'data' / 'demo.db').as_posix()}",
                      API_PORT=os.environ.get("SEO_DEMO_API_PORT","8100"),
                      FRONTEND_PORT=os.environ.get("SEO_DEMO_FRONTEND_PORT","5273"),
                      GSC_SERVICE_ACCOUNT_PATH="")
RUN_DIR = ROOT / ".seo-run" / "demo" if DEMO else Path(os.environ.get("SEO_RUN_DIRECTORY", ROOT / ".seo-run")).resolve()
WEB_ONLY = DEMO or os.environ.get("SEO_WEB_ONLY") == "1"
CRAWLER = not DEMO and os.environ.get("SEO_CRAWLER", "0" if WEB_ONLY else "1") == "1"
ANALYSIS = DEMO or os.environ.get("SEO_ANALYSIS", "0" if WEB_ONLY else "1") == "1"
STATE_FILE = RUN_DIR / "processes.json"
STOP_FILE = RUN_DIR / "stop"
WORKER_READY = RUN_DIR / "worker.ready"
BACKEND_PID = RUN_DIR / "backend.pid"
HOST = "127.0.0.1"
PYTHON = sys.executable
sys.path.insert(0, str(BACKEND))

from app.core.config import absolute_database_url
from app.workers.process_lock import process_lock as file_lock


def config():
    return {**dotenv_values(ENV_FILE), **os.environ}


def port(name, default):
    value = int(config().get(name) or default)
    if not 1 <= value <= 65535:
        raise ValueError(f"{name} must be a valid TCP port.")
    return value


def database_path():
    value = config().get("DATABASE_URL") or "sqlite+aiosqlite:///data/seo_intelligence.db"
    url = make_url(absolute_database_url(value))
    if url.drivername != "sqlite+aiosqlite" or not url.database or url.database == ":memory:" or url.query:
        raise RuntimeError("DATABASE_URL must name a local SQLite file.")
    return Path(url.database).resolve()


def open_database(path, mode="rw"):
    connection = sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=5)
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=5000")
    return connection


def verify_database():
    path = database_path()
    with closing(open_database(path)) as connection:
        if connection.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
            raise RuntimeError("SQLite WAL is disabled. Run scripts/setup-dev.ps1.")
        connection.execute("SELECT version_num FROM alembic_version").fetchone()
        marker=connection.execute("SELECT 1 FROM operations_settings WHERE key = 'synthetic_demo'").fetchone()
        if bool(marker)!=DEMO:
            raise RuntimeError("Use the demo command for demo databases and the standard command for real data.")
    return path


def migrations(*arguments, env=None):
    subprocess.run([PYTHON, "-m", "alembic", "-c", str(BACKEND / "alembic.ini"), *arguments],
                   check=True, env=env)


def write_setting(key, value):
    lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines() if ENV_FILE.exists() else []
    lines = [line for line in lines if line.split("=", 1)[0].strip() != key]
    lines.append(f"{key}={value}")
    tmp = ENV_FILE.with_suffix(".env.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(ENV_FILE)


def setup(args):
    if not ENV_FILE.exists():
        shutil.copyfile(ROOT / ".env.example", ENV_FILE)
    if args.credential_path:
        credentials = Path(args.credential_path).expanduser().resolve(strict=True)
        if not credentials.is_file():
            raise RuntimeError("The Search Console credential path must point to a file.")
        if credentials.is_relative_to(ROOT):
            raise RuntimeError("Store the Search Console key outside the repository before configuring it.")
        write_setting("GSC_SERVICE_ACCOUNT_PATH", json.dumps(credentials.as_posix(), ensure_ascii=False))
    with process_lock() as acquired, file_lock(database_path().with_suffix(".worker.lock")) as worker_idle:
        if not acquired or not worker_idle:
            raise RuntimeError("Stop the application and worker before applying migrations.")
        migrations("upgrade", "head")
        migrations("check")
    verify_database()
    print("Local SQLite connectivity, WAL and Alembic schema verified.")


def process_lock():
    return file_lock(RUN_DIR / "supervisor.lock")


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
        ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t), ("active_process_limit", wintypes.DWORD),
        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
        ("scheduling", wintypes.DWORD),
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", BasicLimits), ("io", ctypes.c_ulonglong * 6),
        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t),
    ]


@contextmanager
def windows_job():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
    ]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateJobObjectW(None, None)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())

        def attach(process):
            if not kernel.AssignProcessToJobObject(handle, int(process._handle)):
                error = ctypes.WinError(ctypes.get_last_error())
                process.terminate()
                process.wait()
                raise error

        yield attach
    finally:
        kernel.CloseHandle(handle)


def state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def write_state(value):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(value), encoding="utf-8")
    tmp.replace(STATE_FILE)


def http_ok(port_number, path):
    try:
        with urlopen(f"http://{HOST}:{port_number}{path}", timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def check_available(port_number):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((HOST, port_number))
        except OSError as exc:
            raise RuntimeError(f"Loopback port {port_number} is in use. Change the port in .env.") from exc


def manage(run_id):
    with process_lock() as acquired:
        if not acquired:
            return
        STOP_FILE.unlink(missing_ok=True)
        STATE_FILE.unlink(missing_ok=True)
        WORKER_READY.unlink(missing_ok=True)
        BACKEND_PID.unlink(missing_ok=True)
        api, frontend = port("API_PORT", 8000), port("FRONTEND_PORT", 5173)
        children = {}
        with windows_job() as attach:
            try:
                verify_database()
                if api == frontend:
                    raise RuntimeError("API_PORT and FRONTEND_PORT must be different.")
                check_available(api)
                check_available(frontend)
                node = shutil.which("node.exe")
                if node is None or not (FRONTEND / "node_modules" / "vite").exists():
                    raise RuntimeError("Run scripts/setup-dev.ps1 to install the frontend dependencies.")
                api_url = f"http://{HOST}:{api}"
                python_env = {**os.environ, "PYTHONUNBUFFERED": "1",
                              "ALLOWED_ORIGINS": f"http://{HOST}:{frontend},http://localhost:{frontend}"}
                # The Node process serves browser assets and has no database or Google settings.
                node_env = {key: value for key, value in os.environ.items()
                            if key.upper() != "DATABASE_URL" and not key.upper().startswith(("GSC_", "GOOGLE_", "SEO_ALERT_"))}
                node_env.update(VITE_PROXY_TARGET=api_url, VITE_DEMO_MODE="1" if DEMO else "0")
                commands = {
                    "backend": ([PYTHON, __file__, "backend"], ROOT, python_env),
                    "frontend": ([node, "native-dev.mjs", str(frontend), str(STOP_FILE)], FRONTEND, node_env),
                    "worker": ([PYTHON, __file__, "worker"], ROOT, python_env),
                }
                if WEB_ONLY:
                    del commands["worker"]
                if ANALYSIS:
                    commands["analysis"] = ([PYTHON, __file__, "analysis"], ROOT, python_env)
                if CRAWLER:
                    commands["crawler"] = ([PYTHON, __file__, "crawler"], ROOT, {**python_env, "GSC_SERVICE_ACCOUNT_PATH": ""})
                for name, (command, directory, env) in commands.items():
                    rotate_log(RUN_DIR / f"{name}.log")
                    with (RUN_DIR / f"{name}.log").open("ab") as log:
                        process = subprocess.Popen(command, cwd=directory, env=env, stdout=log,
                                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                                   creationflags=subprocess.CREATE_NO_WINDOW)
                        attach(process)
                    children[name] = process
                deadline = time.monotonic() + 45
                while not STOP_FILE.exists():
                    failed = [name for name, child in children.items() if child.poll() is not None]
                    if failed:
                        raise RuntimeError(f"Process exited: {', '.join(failed)}. Check the logs in {RUN_DIR}.")
                    worker_ready = WEB_ONLY or WORKER_READY.exists()
                    if worker_ready and http_ok(api, "/healthz/ready") and http_ok(frontend, "/healthz/ready"):
                        break
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Readiness timed out. See .seo-run logs.")
                    time.sleep(.25)
                if not STOP_FILE.exists():
                    process_ids = {"backend": int(BACKEND_PID.read_text(encoding="ascii")),
                                   "frontend": children["frontend"].pid}
                    if ANALYSIS:
                        process_ids["analysis"] = children["analysis"].pid
                    if CRAWLER:
                        process_ids["crawler"] = children["crawler"].pid
                    if not WEB_ONLY:
                        process_ids["worker"] = int(WORKER_READY.read_text(encoding="ascii"))
                    write_state({"supervisor": os.getpid(), "run_id": run_id, "api_port": api,
                                 "frontend_port": frontend, "processes": process_ids})
                while not STOP_FILE.exists():
                    failed = [name for name, child in children.items() if child.poll() is not None]
                    if failed:
                        raise RuntimeError(f"Process exited: {', '.join(failed)}. Check the logs in {RUN_DIR}.")
                    time.sleep(.25)
            finally:
                STOP_FILE.touch()
                deadline = time.monotonic() + 20
                for child in children.values():
                    try:
                        child.wait(timeout=max(0, deadline - time.monotonic()))
                    except subprocess.TimeoutExpired:
                        print(f"Graceful shutdown timed out for owned process {child.pid}; closing its Windows Job.", flush=True)
                STATE_FILE.unlink(missing_ok=True)
                WORKER_READY.unlink(missing_ok=True)
                BACKEND_PID.unlink(missing_ok=True)


def rotate_log(path):
    limit=int(config().get("SEO_LOG_ROTATE_BYTES",0))
    if limit>0 and path.is_file() and path.stat().st_size>=limit:
        path.rename(path.with_name(f"{path.name}.{time.time_ns()}"))

def start():
    with process_lock() as acquired:
        if not acquired:
            print("Application already starting or running. Use scripts/status.ps1.")
            return
        # Check database before detaching so configuration errors surface immediately.
        verify_database()
    run_id = secrets.token_hex(16)
    with (RUN_DIR / "supervisor.log").open("ab") as log:
        supervisor = subprocess.Popen([PYTHON, __file__, "manage", run_id], stdout=log,
                                      stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                      creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 55
    while time.monotonic() < deadline:
        current = state()
        if current and supervisor.poll() is None and current.get("run_id") == run_id:
            print(f"Frontend http://{HOST}:{current['frontend_port']}")
            print(f"Backend  http://{HOST}:{current['api_port']}")
            if "worker" in current["processes"]:
                print(f"Worker PID {current['processes']['worker']}")
            return
        if supervisor.poll() is not None:
            with process_lock() as acquired:
                if not acquired:
                    print("Application already starting or running.")
                    return
            raise RuntimeError(f"Startup failed. Check the logs in {RUN_DIR}.")
        time.sleep(.25)
    raise RuntimeError("Startup timed out. Use scripts/status.ps1 and inspect .seo-run logs.")


def stop():
    deadline = time.monotonic() + 28
    while time.monotonic() < deadline:
        with process_lock() as acquired:
            if acquired:
                print("Application processes are stopped.")
                return
            STOP_FILE.touch()
        time.sleep(.25)
    raise RuntimeError("Shutdown is still in progress. See .seo-run/supervisor.log.")


async def wait_for_stop():
    while not STOP_FILE.exists():
        await asyncio.sleep(.25)


async def run_backend():
    import uvicorn

    BACKEND_PID.write_text(str(os.getpid()), encoding="ascii")
    server = uvicorn.Server(uvicorn.Config("app.main:app", host=HOST, port=port("API_PORT", 8000),
                                          timeout_graceful_shutdown=10))
    async def signal_shutdown():
        await wait_for_stop()
        server.should_exit = True

    watcher = asyncio.create_task(signal_shutdown())
    try:
        await server.serve()
    finally:
        watcher.cancel()


async def run_worker():
    from app.core.logging import setup_logging
    from app.workers.scheduler import run_scheduler

    setup_logging()
    stop_event = asyncio.Event()

    async def signal_shutdown():
        await wait_for_stop()
        stop_event.set()

    watcher = asyncio.create_task(signal_shutdown())
    try:
        await run_scheduler(stop_event, lambda: WORKER_READY.write_text(str(os.getpid()), encoding="ascii"))
    finally:
        watcher.cancel()


async def run_analysis(crawler=False):
    from app.core.logging import setup_logging
    from app.workers.analysis import run_analysis_worker

    setup_logging()
    stop_event = asyncio.Event()

    async def signal_shutdown():
        await wait_for_stop()
        stop_event.set()

    watcher = asyncio.create_task(signal_shutdown())
    try:
        if crawler:
            from app.crawler.worker import worker
            await worker(stop_event)
        else:
            from app.workers.inspection import inspection_worker
            from app.workers.operations import operations_worker
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(run_analysis_worker(stop_event))
                if not DEMO:
                    tasks.create_task(inspection_worker(stop_event))
                    tasks.create_task(operations_worker(stop_event))
    finally:
        watcher.cancel()


def status(args):
    with process_lock() as acquired:
        current = {} if acquired else state()
        print("Application stopped." if acquired else "Application running or starting.")
    if current:
        for name, pid in current["processes"].items():
            print(f"{name}: PID {pid}")
        for path in ("/healthz/live", "/healthz/ready"):
            print(f"Backend {path}: {'OK' if http_ok(current['api_port'], path) else 'unavailable'}")
        print(f"Frontend and API proxy: {'OK' if http_ok(current['frontend_port'], '/healthz/ready') else 'unavailable'}")
    path = verify_database()
    with closing(open_database(path)) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        print(f"SQLite OK (WAL), migration {revision[0] if revision else 'unversioned'}")
        scheduler_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='apscheduler_jobs'"
        ).fetchone()
        if scheduler_table:
            for job_id, next_run in connection.execute("SELECT id, next_run_time FROM apscheduler_jobs ORDER BY id"):
                due = datetime.fromtimestamp(next_run).astimezone().isoformat() if next_run else "paused"
                print(f"Scheduled {job_id}: {due}")
        print("Sync queue:", dict(connection.execute("SELECT status, count(*) FROM sync_jobs GROUP BY status")))
    if args.check_google:
        google_status()


def google_status():
    from app.core.config import settings
    from app.integrations.google_search_console.auth import get_gsc_service
    from app.integrations.google_search_console.sites import list_sites

    if not settings.gsc_configured or not Path(settings.gsc_service_account_path).is_file():
        raise RuntimeError("Google credential file is missing. Configure it with setup-dev.ps1 -CredentialPath.")
    try:
        properties = list_sites(get_gsc_service(settings.gsc_service_account_path))
    except Exception:
        raise RuntimeError("Search Console connectivity failed. Check credentials and granted property permissions.") from None
    accessible = sum(item["is_verified"] for item in properties)
    print(f"Search Console connection OK. Accessible properties: {accessible}.")
    if not accessible:
        raise RuntimeError("Grant the service account access to a Search Console property.")


def test(args):
    subprocess.run([PYTHON, "-m", "pytest"], cwd=BACKEND, check=True)
    node = shutil.which("node.exe")
    if node is None:
        raise RuntimeError("Node.js is missing.")
    subprocess.run([node, "node_modules/vitest/vitest.mjs", "run"], cwd=FRONTEND, check=True)
    if args.browser:
        subprocess.run([node, "node_modules/@playwright/test/cli.js", "test"], cwd=FRONTEND, check=True)


def validate_snapshot(connection):
    if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise RuntimeError("SQLite integrity check failed.")
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("SQLite backup has foreign key violations.")
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"alembic_version", "projects", "sync_jobs", "gsc_property_daily"} <= tables:
        raise RuntimeError("The file is not a Promere SEO database.")


def online_backup(source, destination):
    """Copy a consistent SQLite snapshot even while another connection is writing."""
    if destination.exists():
        raise RuntimeError("The backup destination already exists.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(open_database(source, mode="ro")) as original, closing(sqlite3.connect(destination)) as copy:
            original.backup(copy, pages=256, sleep=.05)
            copy.execute("PRAGMA journal_mode=DELETE")
            validate_snapshot(copy)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def backup(args):
    source = verify_database()
    directory = Path(args.destination).resolve() if args.destination else ROOT / "backups"
    destination = directory / f"seo_intelligence-{datetime.now():%Y%m%d-%H%M%S-%f}.db"
    online_backup(source, destination)
    print(f"Backup verified: {destination}")


def restore(args):
    source = Path(args.source).resolve(strict=True)
    target = database_path()
    if source == target:
        raise RuntimeError("Choose a separate backup file.")
    with process_lock() as app_idle, file_lock(target.with_suffix(".worker.lock")) as worker_idle:
        if not app_idle or not worker_idle:
            raise RuntimeError("Stop the application and worker before restoring.")
        staged = target.with_name(f"{target.stem}.restore-{os.getpid()}.db")
        try:
            online_backup(source, staged)
            staging_env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{staged.as_posix()}"}
            migrations("upgrade", "head", env=staging_env)
            with closing(open_database(staged)) as connection:
                validate_snapshot(connection)
                marker=connection.execute("SELECT 1 FROM operations_settings WHERE key='synthetic_demo'").fetchone()
                if bool(marker)!=DEMO:
                    raise RuntimeError("Cannot restore a demo backup into a standard profile or vice versa.")
                if connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                    raise RuntimeError("Could not close the SQLite WAL before restoring.")
            if target.exists():
                backup(argparse.Namespace(destination=None))
                with closing(open_database(target)) as connection:
                    if connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                        raise RuntimeError("Could not close the SQLite WAL before restoring.")
            # The staged file is standalone and in the same directory for atomic publication.
            staged.replace(target)
            with closing(open_database(target)) as connection:
                if connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                    raise RuntimeError("Restored file is valid but SQLite could not enable WAL.")
            print(f"Restored {target}")
        finally:
            staged.unlink(missing_ok=True)


def seed_demo():
    if not DEMO:
        raise RuntimeError("Run scripts/demo.ps1 to initialize the separate demo profile.")
    with process_lock() as idle:
        if not idle:
            return
        migrations("upgrade", "head")
        from app.demo import seed
        asyncio.run(seed())


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup").add_argument("--credential-path")
    commands.add_parser("demo-setup")
    commands.add_parser("manage").add_argument("run_id")
    for name in ("start", "stop", "backend", "worker", "analysis", "crawler"):
        commands.add_parser(name)
    commands.add_parser("status").add_argument("--check-google", action="store_true")
    commands.add_parser("test").add_argument("--browser", action="store_true")
    commands.add_parser("backup").add_argument("--destination")
    restore_command=commands.add_parser("restore")
    restore_command.add_argument("source")
    restore_command.add_argument("--confirm",action="store_true")
    args = parser.parse_args()
    if args.command=="restore" and not args.confirm:
        parser.error("Restoration requires explicit --confirm.")
    operations = {
        "demo-setup": seed_demo,
        "setup": lambda: setup(args), "start": start, "stop": stop, "manage": lambda: manage(args.run_id),
        "backend": lambda: asyncio.run(run_backend()), "worker": lambda: asyncio.run(run_worker()),
        "analysis": lambda: asyncio.run(run_analysis()), "crawler": lambda: asyncio.run(run_analysis(crawler=True)), "status": lambda: status(args), "test": lambda: test(args),
        "backup": lambda: backup(args), "restore": lambda: restore(args),
    }
    try:
        operations[args.command]()
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        print(f"Error: {exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
