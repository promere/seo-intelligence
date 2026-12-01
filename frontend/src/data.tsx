import { useEffect, useState, type ReactNode } from "react";
import { request } from "./api";

export const errorText = (e: unknown) => e instanceof Error ? e.message : String(e);

export function useData<T>(path: string | undefined, poll = 0) {
  const [result, setResult] = useState<{ path?: string; data?: T; error?: string }>({});
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const load = () => void request<T>(path, { signal: controller.signal }).then(
      data => { if (!controller.signal.aborted) setResult({ path, data }); },
      error => { if (!controller.signal.aborted) setResult({ path, error: errorText(error) }); },
    );
    load();
    const interval = poll ? window.setInterval(load, poll) : undefined;
    return () => { controller.abort(); clearInterval(interval); };
  }, [path, poll, revision]);
  return { ...(result.path === path ? result : {}), refresh: () => setRevision(value => value + 1) };
}

export function Status({ error, children }: { error?: string; children?: ReactNode }) {
  return <p className={error ? "message error" : "message"} role={error ? "alert" : "status"}>{error || children}</p>;
}
