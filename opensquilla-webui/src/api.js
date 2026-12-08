const BASE = "";

async function req(method, url, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    if (body instanceof FormData) {
      opts.body = body;
    } else {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
  }
  const resp = await fetch(BASE + url, opts);
  if (!resp.ok) {
    let detail = "";
    try {
      const j = await resp.json();
      detail = j.error || j.message || JSON.stringify(j);
    } catch {
      detail = await resp.text();
    }
    throw new Error(`HTTP ${resp.status}: ${String(detail).slice(0, 400)}`);
  }
  return resp.json();
}

export const api = {
  get: (u) => req("GET", u),
  post: (u, b) => req("POST", u, b ?? {}),
  patch: (u, b) => req("PATCH", u, b),
  del: (u) => req("DELETE", u),
  postForm: (u, fd) => req("POST", u, fd),
};

export function fmtMs(v) {
  if (v == null) return "—";
  if (v < 1000) return `${v} ms`;
  return `${(v / 1000).toFixed(2)} s`;
}

export function fmtTime(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export const STATUS_COLORS = {
  UP: "#22c55e",
  AUTH_ERROR: "#ef4444",
  NOT_FOUND: "#f59e0b",
  RATE_LIMITED: "#f97316",
  SERVER_ERROR: "#dc2626",
  TIMEOUT: "#a855f7",
  NETWORK_ERROR: "#64748b",
};
