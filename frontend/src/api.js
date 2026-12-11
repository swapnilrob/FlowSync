// Thin API client. All data comes from the FlowSync backend (synthetic simulation).
export const API = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api";

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail);
    this.status = status;
  }
}

async function req(method, path, body) {
  let res;
  try {
    res = await fetch(API + path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Cannot reach the FlowSync API. Is uvicorn running on port 8000?");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;
    throw new ApiError(res.status, typeof d === "string" ? d : JSON.stringify(d ?? res.statusText));
  }
  return data;
}

export const get = (p) => req("GET", p);
export const post = (p, body) => req("POST", p, body ?? {});

export function fmtClock(s) {
  if (s == null) return "--:--:--";
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60);
  return [h, m, sec].map((x) => String(x).padStart(2, "0")).join(":");
}

export const MODE_LABEL = { fixed: "A · Fixed schedule", headway: "B · Headway control", flowsync: "C · FlowSync" };
export const MODE_COLOR = { fixed: "#338ced", headway: "#e76624", flowsync: "#00a888" };
