"""Native SQLite maintenance shared by scheduled and interactive operations."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3

from sqlalchemy.engine import make_url

from app.core.config import PROJECT_ROOT, settings

BACKUP_NAME=re.compile(r"seo_intelligence-\d{8}-\d{6}-\d{6}\.db\Z")


def database_path():
    return Path(make_url(settings.database_url).database).resolve()


def connect(path,readonly=True):
    return sqlite3.connect(path.as_uri()+("?mode=ro" if readonly else "?mode=rw"),uri=True,timeout=5)


def verify(path):
    with closing(connect(path)) as db:
        integrity=db.execute("PRAGMA integrity_check").fetchall()
        foreign=db.execute("PRAGMA foreign_key_check").fetchmany(30)
        version=db.execute("SELECT version_num FROM alembic_version").fetchone()
        names={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if integrity != [("ok",)] or foreign or not version or not {"projects","sync_jobs","gsc_property_daily"}<=names:
            raise RuntimeError("Database integrity or foreign-key verification failed.")
        return {"integrity":"ok","foreign_key_violations":0,"revision":version[0]}


def backup_directory(config):
    value=config.get("destination","")
    return Path(value).expanduser().resolve() if value else PROJECT_ROOT/"backups"


def backup_paths(directory):
    if not directory.is_dir():
        return []
    return sorted((path for path in directory.iterdir() if not path.is_symlink() and path.is_file()
                   and BACKUP_NAME.fullmatch(path.name)),key=lambda path:path.name,reverse=True)


def make_backup(directory, source=None):
    source=source or database_path()
    directory.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(settings.local_timezone)
    final=directory/f"seo_intelligence-{stamp:%Y%m%d-%H%M%S-%f}.db"
    temporary=final.with_suffix(".db.partial")
    try:
        with closing(connect(source)) as main, closing(sqlite3.connect(temporary)) as copy:
            main.backup(copy,pages=256,sleep=.05)
            copy.execute("PRAGMA journal_mode=DELETE")
        result=verify(temporary)
        temporary.replace(final)
        return {**result,"file":str(final),"size":final.stat().st_size,"verified":datetime.now(timezone.utc).isoformat()}
    finally:
        temporary.unlink(missing_ok=True)


def stats(path=None):
    path=path or database_path()
    with closing(connect(path)) as db:
        values={}
        for key in ("page_count","page_size","freelist_count","journal_mode"):
            values[key]=db.execute("PRAGMA "+key).fetchone()[0]
        try:
            values["tables"]=[{"name":name,"bytes":size} for name,size in db.execute(
                "SELECT name,sum(pgsize) FROM dbstat GROUP BY name ORDER BY sum(pgsize) DESC LIMIT 30")]
        except sqlite3.OperationalError:
            values["tables"]=[]
    wal=path.with_name(path.name+"-wal")
    values["main_bytes"]=path.stat().st_size
    values["wal_bytes"]=wal.stat().st_size if wal.exists() else 0
    return values


def checkpoint(path=None):
    with closing(connect(path or database_path(),readonly=False)) as db:
        busy,log,done=db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
    return {"busy":busy,"frames":log,"checkpointed":done}


def native_process():
    import ctypes
    import os
    import time
    if os.name!="nt":
        return {"cpu_seconds":round(time.process_time(),3)}
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_=[("cb",wintypes.DWORD),("PageFaultCount",wintypes.DWORD),*( (name,ctypes.c_size_t) for name in (
            "PeakWorkingSetSize","WorkingSetSize","QuotaPeakPagedPoolUsage","QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage","QuotaNonPagedPoolUsage","PagefileUsage","PeakPagefileUsage"))]
    current=ctypes.windll.kernel32.GetCurrentProcess
    current.restype=wintypes.HANDLE
    counters=Counters()
    counters.cb=ctypes.sizeof(Counters)
    info=ctypes.windll.psapi.GetProcessMemoryInfo
    info.argtypes=(wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD)
    available=info(current(),ctypes.byref(counters),counters.cb)
    return {"cpu_seconds":round(time.process_time(),3),"working_set":counters.WorkingSetSize if available else None,
            "peak_working_set":counters.PeakWorkingSetSize if available else None}


def supervisor_state():
    import ctypes
    import json
    import os
    from ctypes import wintypes
    folder=Path(os.environ.get("SEO_RUN_DIRECTORY",PROJECT_ROOT/".seo-run"))
    try:
        state=json.loads((folder/"processes.json").read_text())
        pid=int(state["supervisor"])
    except (OSError,ValueError,KeyError,TypeError):
        return "Unavailable"
    if os.name!="nt":
        return "Configured"
    kernel=ctypes.windll.kernel32
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes=(wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes=(wintypes.HANDLE,)
    handle=kernel.OpenProcess(0x1000,False,pid)
    if not handle:
        return "Unavailable"
    code=wintypes.DWORD()
    try:
        return "Running" if kernel.GetExitCodeProcess(handle,ctypes.byref(code)) and code.value==259 else "Stopped"
    finally:
        kernel.CloseHandle(handle)
