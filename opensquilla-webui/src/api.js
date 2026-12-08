const BASE = "";
const TOKEN_KEY = "squillachat_jwt";

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function setToken(t) {
  localStorage.setItem(TOKEN_KEY, t);
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
}

async function handle401(resp) {
  if (resp.status === 401) {
    clearToken();
    window.dispatchEvent(new CustomEvent("squillachat:unauthorized"));
  }
}

async function req(method, url, body) {
  const opts = { method, headers: {} };
  const token = getToken();
  if (token) opts.headers["Authorization"] = `Bearer ${token}`;
  if (body !== undefined) {
    if (body instanceof FormData) {
      opts.body = body;
    } else {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
  }
  const resp = await fetch(BASE + url, opts);
  if (resp.status === 401 && !url.startsWith("/api/auth/")) {
    clearToken();
    window.dispatchEvent(new CustomEvent("squillachat:unauthorized"));
    throw new Error("登录已过期，请重新登录");
  }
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

/** Authenticated SSE fetch for chat streaming. */
export function authFetch(url, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  return fetch(url, { ...opts, headers });
}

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
