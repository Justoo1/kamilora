const DEVICE_ID_KEY = "kamilora_device_id";

/** crypto.randomUUID() requires a secure context (HTTPS/localhost) and isn't
 *  available in every browser/test environment — fall back through
 *  getRandomValues, then plain Math.random. This id is not a security
 *  token, just a stable per-browser label, so Math.random() entropy is
 *  fine as a last resort. */
function generateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    return "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
      (
        Number(c) ^
        (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (Number(c) / 4)))
      ).toString(16),
    );
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

/**
 * Persistent per-browser-profile id, shared automatically across every tab
 * of this browser via localStorage. Mirrored into a plain (JS-writable)
 * cookie of the same name so it's also available on the one auth request the
 * frontend doesn't originate as a fetch() call — the SSO callback, which the
 * browser reaches via a top-level redirect from Azure AD and can never carry
 * a custom header.
 */
export function getDeviceId(): string {
  if (typeof window === "undefined") return "";

  let id = "";
  try {
    id = localStorage.getItem(DEVICE_ID_KEY) ?? "";
  } catch {
    // Storage disabled (private mode, blocked site data) — degrade to "no
    // device id"; the backend falls back to its pre-device-scoping behavior.
  }

  if (!id) {
    id = generateId();
    try {
      localStorage.setItem(DEVICE_ID_KEY, id);
    } catch {
      // Best effort — still usable for this page load even if it can't persist.
    }
  }

  try {
    document.cookie = `${DEVICE_ID_KEY}=${id}; path=/; SameSite=Lax; max-age=31536000`;
  } catch {
    // Cookie write can throw under strict privacy settings — non-fatal, the
    // header still carries the id for every normal fetch() call.
  }

  return id;
}
