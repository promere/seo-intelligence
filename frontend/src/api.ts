export const apiBase = "/api/v1";

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(apiBase + path, {
    ...options,
    headers: { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail :
      Array.isArray(body.detail) ? body.detail.map((item: { msg: string }) => item.msg).join(" ") :
        `Request failed (${response.status}).`);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

export function shiftDate(date: string, days: number) {
  const time = new Date(date + "T00:00:00Z");
  time.setUTCDate(time.getUTCDate() + days);
  return time.toISOString().slice(0, 10);
}

export function previousPeriod(start: string, end: string) {
  const days = Math.round((Date.parse(end) - Date.parse(start)) / 86_400_000) + 1;
  return { compare_start: shiftDate(start, -days), compare_end: shiftDate(start, -1) };
}

export function pacificToday() {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "America/Los_Angeles" }).format(new Date());
}
