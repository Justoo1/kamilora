/**
 * The device's IndexedDB database for offline use. Three stores:
 * - `meta`: the device profile (who set it up, the wrapped data key, when it
 *   last synced). Not secret, but nothing personal beyond the owner's name.
 * - `data`: the downloaded bundles and the sync log, each encrypted.
 * - `outbox`: changes waiting to be sent. The class, date and state are
 *   readable (so the header can count them without the PIN); the marks and
 *   scores themselves are encrypted.
 */

export const DB_NAME = "kamilora-offline";
const DB_VERSION = 1;

export type StoreName = "meta" | "data" | "outbox";

let opening: Promise<IDBDatabase> | null = null;

export function offlineSupported(): boolean {
  return typeof indexedDB !== "undefined" && typeof crypto !== "undefined" && !!crypto.subtle;
}

function openDb(): Promise<IDBDatabase> {
  if (opening) return opening;
  opening = new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta");
      if (!db.objectStoreNames.contains("data")) db.createObjectStore("data");
      if (!db.objectStoreNames.contains("outbox")) {
        db.createObjectStore("outbox", { keyPath: "id" });
      }
    };
    request.onsuccess = () => {
      const db = request.result;
      // Another tab upgrading or deleting: let it, and reopen next time.
      db.onversionchange = () => {
        db.close();
        opening = null;
      };
      resolve(db);
    };
    request.onerror = () => {
      opening = null;
      reject(request.error ?? new Error("Couldn't open this device's offline storage."));
    };
  });
  return opening;
}

function done<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function withStore<T>(
  store: StoreName,
  mode: IDBTransactionMode,
  run: (s: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  const db = await openDb();
  const tx = db.transaction(store, mode);
  const finished = new Promise<void>((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error ?? new Error("Offline storage write was abandoned."));
  });
  const result = await done(run(tx.objectStore(store)));
  await finished;
  return result;
}

export async function idbGet<T>(store: StoreName, key: string): Promise<T | undefined> {
  return withStore(store, "readonly", (s) => s.get(key) as IDBRequest<T | undefined>);
}

export async function idbAll<T>(store: StoreName): Promise<T[]> {
  return withStore(store, "readonly", (s) => s.getAll() as IDBRequest<T[]>);
}

export async function idbPut(store: StoreName, value: unknown, key?: string): Promise<void> {
  await withStore(store, "readwrite", (s) => (key === undefined ? s.put(value) : s.put(value, key)));
}

export async function idbDelete(store: StoreName, key: string): Promise<void> {
  await withStore(store, "readwrite", (s) => s.delete(key));
}

export async function idbCount(store: StoreName): Promise<number> {
  return withStore(store, "readonly", (s) => s.count());
}

export async function idbClear(store: StoreName): Promise<void> {
  await withStore(store, "readwrite", (s) => s.clear());
}
