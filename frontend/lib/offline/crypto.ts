/**
 * Encryption for what a device keeps for working with no connection.
 *
 * A random data key encrypts every record (AES-GCM, 256 bits). The data key
 * itself is stored only encrypted ("wrapped") under a key derived from the
 * person's PIN or passphrase (PBKDF2-SHA-256). A wrong PIN fails to unwrap
 * it: AES-GCM's tag check is the PIN check, so nothing that could confirm a
 * guess is stored beside it.
 *
 * Values are stored as base64 text, not binary, so the same records read
 * back identically in every browser and in the tests.
 */

export const PBKDF2_ITERATIONS = 310_000;

/** An encrypted value: base64 nonce and base64 ciphertext (tag included). */
export interface Sealed {
  iv: string;
  ct: string;
}

// Made on first use: some test environments load this module (through the
// auth context) without TextEncoder, and never encrypt anything.
const encode = (text: string) => new TextEncoder().encode(text);
const decode = (bytes: ArrayBuffer) => new TextDecoder().decode(bytes);

export function randomBytes(length: number): Uint8Array<ArrayBuffer> {
  return crypto.getRandomValues(new Uint8Array(length));
}

export function toBase64(bytes: ArrayBuffer | Uint8Array): string {
  const view = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let text = "";
  for (let i = 0; i < view.length; i += 0x8000) {
    text += String.fromCharCode(...view.subarray(i, i + 0x8000));
  }
  return btoa(text);
}

export function fromBase64(text: string): Uint8Array<ArrayBuffer> {
  const raw = atob(text);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

/** The key that wraps the data key, from the PIN. */
export async function deriveWrappingKey(
  pin: string,
  salt: Uint8Array<ArrayBuffer>,
  iterations = PBKDF2_ITERATIONS,
): Promise<CryptoKey> {
  const base = await crypto.subtle.importKey(
    "raw",
    encode(pin.normalize("NFKC")),
    "PBKDF2",
    false,
    ["deriveKey"],
  );
  return crypto.subtle.deriveKey(
    { name: "PBKDF2", salt, iterations, hash: "SHA-256" },
    base,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
}

async function importDataKey(raw: Uint8Array<ArrayBuffer>): Promise<CryptoKey> {
  // Not extractable: once in use, the data key can't be read back out.
  return crypto.subtle.importKey("raw", raw, { name: "AES-GCM" }, false, [
    "encrypt",
    "decrypt",
  ]);
}

async function encryptBytes(key: CryptoKey, bytes: Uint8Array<ArrayBuffer>): Promise<Sealed> {
  const iv = randomBytes(12);
  const ct = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, bytes);
  return { iv: toBase64(iv), ct: toBase64(ct) };
}

async function decryptBytes(key: CryptoKey, sealed: Sealed): Promise<ArrayBuffer> {
  return crypto.subtle.decrypt(
    { name: "AES-GCM", iv: fromBase64(sealed.iv) },
    key,
    fromBase64(sealed.ct),
  );
}

/** A new data key, and that key wrapped under `wrappingKey` for storing. */
export async function newDataKey(
  wrappingKey: CryptoKey,
): Promise<{ key: CryptoKey; wrapped: Sealed }> {
  const raw = randomBytes(32);
  const wrapped = await encryptBytes(wrappingKey, raw);
  const key = await importDataKey(raw);
  raw.fill(0);
  return { key, wrapped };
}

/** The data key, or a rejected promise when the PIN was wrong. */
export async function unwrapDataKey(
  wrappingKey: CryptoKey,
  wrapped: Sealed,
): Promise<CryptoKey> {
  const raw = new Uint8Array(await decryptBytes(wrappingKey, wrapped));
  try {
    return await importDataKey(raw);
  } finally {
    raw.fill(0);
  }
}

export async function seal(key: CryptoKey, value: unknown): Promise<Sealed> {
  return encryptBytes(key, encode(JSON.stringify(value)));
}

export async function unseal<T>(key: CryptoKey, sealed: Sealed): Promise<T> {
  return JSON.parse(decode(await decryptBytes(key, sealed))) as T;
}
