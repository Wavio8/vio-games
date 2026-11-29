export const refreshMargin = 45;
let pendingSession;

export async function api(path, {method = "GET", data} = {}) {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    cache: "no-store",
    headers: data === undefined ? {} : {"Content-Type": "application/json"},
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (response.status === 204) return null;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const message = typeof body?.detail === "string" ? body.detail : (
      response.status === 422 ? "Проверьте email и формат кода." : "Не удалось выполнить запрос."
    );
    const error = new Error(message);
    error.status = response.status;
    error.retryAfter = Number(response.headers.get("Retry-After")) || 0;
    throw error;
  }
  return body;
}

async function readSession() {
  try {
    return await api("/api/auth/session");
  } catch (error) {
    if (error.status !== 401) throw error;
    return null;
  }
}

export function authLock(change) {
  return navigator.locks ? navigator.locks.request("arcade-auth", change) : change();
}

export function ensureSession() {
  if (pendingSession) return pendingSession;
  pendingSession = authLock(async () => {
    const session = await readSession();
    if (session && (!session.can_refresh || session.access_expires_in > refreshMargin)) return session;
    try {
      return await api("/api/auth/refresh", {method: "POST"});
    } catch (error) {
      if (error.status !== 401) throw error;
      return readSession();
    }
  }).finally(() => { pendingSession = undefined; });
  return pendingSession;
}

