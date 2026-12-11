/**
 * The room screen tablet's own API calls. The tablet has no Kamilora login: it
 * sends its device key (from enrolment) as X-Room-Screen-Token. It doesn't use
 * apiClient, which treats a 401 as an expired session and sends people to the
 * login page; a tablet has no session (the server answers 403 instead).
 */

import { API_BASE, ApiError } from "@/lib/api-client";

const TOKEN_KEY = "kamilora_room_screen_key";

export interface RoomScreenPerson {
  user_id: string;
  name: string;
  has_pin: boolean;
}

export interface RoomScreenTask {
  task_id: string;
  title: string;
  start: string;
  end: string;
  state: string;
  state_label: string;
  open: boolean;
  people: RoomScreenPerson[];
}

export interface RoomScreenAgenda {
  screen: string;
  room_name: string;
  date: string;
  tasks: RoomScreenTask[];
  phone_url: string;
  qr_svg: string;
  actions: { code: string; label: string }[];
  not_done_reasons: { code: string; label: string }[];
}

export function storedKey(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function storeKey(key: string | null) {
  try {
    if (key) window.localStorage.setItem(TOKEN_KEY, key);
    else window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Private mode: the tablet enrols again next time.
  }
}

function csrfCookie(): string | null {
  const m = document.cookie.match(/(?:^|;\s*)kamilora_csrf_token=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : null;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  const key = storedKey();
  if (key) headers.set("X-Room-Screen-Token", key);
  if (init.method && init.method !== "GET") {
    // Every change needs the CSRF cookie echoed; a tablet gets one anonymously.
    if (!csrfCookie()) await fetch(`${API_BASE}/auth/csrf-token`, { credentials: "include" }).catch(() => undefined);
    const csrf = csrfCookie();
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers, credentials: "include" });
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new ApiError(
      body?.message ?? body?.detail ?? "Something went wrong.",
      res.status,
      body?.code ?? null,
      body?.details ?? null,
    );
  }
  return body as T;
}

export function enrolScreen(code: string) {
  return call<{ token: string; name: string; room_name: string }>("/facility/room-screen/enrol", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export function getScreenAgenda() {
  return call<RoomScreenAgenda>("/facility/room-screen/agenda");
}

export function checkInOnScreen(body: {
  task_id: string;
  user_id: string;
  pin: string;
  action: string;
  reason?: string | null;
  note?: string | null;
}) {
  return call<{ name: string }>("/facility/room-screen/check-in", {
    method: "POST",
    body: JSON.stringify(body),
  });
}
