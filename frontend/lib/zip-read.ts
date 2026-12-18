/**
 * Reading a .zip in the browser, with no dependency: the End of Central
 * Directory record, the central directory, and each entry's bytes, stored
 * (method 0) or deflated (method 8, through the platform's
 * `DecompressionStream("deflate-raw")`).
 *
 * Only what the bulk photo upload needs: plain zips as phones, Windows,
 * macOS and the usual tools write them. ZIP64, encrypted entries and other
 * compression methods are refused with a message saying so. Directories,
 * `__MACOSX/` resource forks and dot-files are skipped.
 *
 * Zip-bomb guards: at most `MAX_ENTRIES` files and `MAX_TOTAL_BYTES` once
 * expanded, checked against the sizes the central directory declares before
 * anything is read, and again while each entry inflates (a declared size can
 * lie).
 */

export const MAX_ENTRIES = 2000;
export const MAX_TOTAL_BYTES = 500 * 1024 * 1024;

const SIG_EOCD = 0x06054b50;
const SIG_ZIP64_LOCATOR = 0x07064b50;
const SIG_CENTRAL = 0x02014b50;
const SIG_LOCAL = 0x04034b50;
const EOCD_MIN = 22;
const EOCD_SEARCH = EOCD_MIN + 0xffff; // the record plus the longest comment

export class ZipError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ZipError";
  }
}

export interface ZipEntry {
  /** The path inside the zip, e.g. "Primary 3A/STU00042.jpg". */
  name: string;
  /** Size once expanded, as the zip declares it. */
  size: number;
  read(): Promise<Blob>;
}

const MIME_BY_EXT: Record<string, string> = {
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  png: "image/png",
  webp: "image/webp",
  heic: "image/heic",
  heif: "image/heif",
  gif: "image/gif",
};

function mimeOf(name: string): string {
  const ext = name.toLowerCase().split(".").pop() ?? "";
  return MIME_BY_EXT[ext] ?? "application/octet-stream";
}

async function bytes(blob: Blob, start: number, end: number): Promise<DataView> {
  const buf = await blob.slice(start, end).arrayBuffer();
  return new DataView(buf);
}

/** True for entries a person did not put there on purpose. */
function skipped(name: string): boolean {
  if (name.endsWith("/")) return true;
  const parts = name.split("/");
  if (parts.includes("__MACOSX")) return true;
  const base = parts[parts.length - 1] ?? "";
  return base === "" || base.startsWith(".");
}

/** Created on first use: some test environments have no TextDecoder at import. */
let utf8: TextDecoder | null = null;
function decodeName(bytes: Uint8Array): string {
  utf8 ??= new TextDecoder("utf-8");
  return utf8.decode(bytes);
}

interface CentralEntry {
  name: string;
  method: number;
  compressedSize: number;
  size: number;
  localOffset: number;
}

async function findEocd(zip: Blob): Promise<{ view: DataView; at: number }> {
  if (zip.size < EOCD_MIN) throw new ZipError("This isn't a zip file.");
  const start = Math.max(0, zip.size - EOCD_SEARCH);
  const view = await bytes(zip, start, zip.size);
  for (let i = view.byteLength - EOCD_MIN; i >= 0; i--) {
    if (view.getUint32(i, true) === SIG_EOCD) return { view, at: i };
  }
  throw new ZipError("This isn't a zip file, or it is damaged.");
}

async function centralDirectory(zip: Blob): Promise<CentralEntry[]> {
  const { view, at } = await findEocd(zip);
  if (at >= 20 && view.getUint32(at - 20, true) === SIG_ZIP64_LOCATOR) {
    throw new ZipError("This zip uses the ZIP64 format, which can't be read here. Zip fewer or smaller files.");
  }
  const disk = view.getUint16(at + 4, true);
  const count = view.getUint16(at + 10, true);
  const cdSize = view.getUint32(at + 12, true);
  const cdOffset = view.getUint32(at + 16, true);
  if (count === 0xffff || cdSize === 0xffffffff || cdOffset === 0xffffffff) {
    throw new ZipError("This zip uses the ZIP64 format, which can't be read here. Zip fewer or smaller files.");
  }
  if (disk !== 0) throw new ZipError("Split (multi-part) zips can't be read here.");
  if (count > MAX_ENTRIES) {
    throw new ZipError(`This zip holds ${count} files; the most is ${MAX_ENTRIES}.`);
  }
  if (cdOffset + cdSize > zip.size) throw new ZipError("This zip is damaged.");

  const cd = await bytes(zip, cdOffset, cdOffset + cdSize);
  const out: CentralEntry[] = [];
  let p = 0;
  for (let i = 0; i < count; i++) {
    if (p + 46 > cd.byteLength || cd.getUint32(p, true) !== SIG_CENTRAL) {
      throw new ZipError("This zip is damaged.");
    }
    const flags = cd.getUint16(p + 8, true);
    const method = cd.getUint16(p + 10, true);
    const compressedSize = cd.getUint32(p + 20, true);
    const size = cd.getUint32(p + 24, true);
    const nameLen = cd.getUint16(p + 28, true);
    const extraLen = cd.getUint16(p + 30, true);
    const commentLen = cd.getUint16(p + 32, true);
    const localOffset = cd.getUint32(p + 42, true);
    if (p + 46 + nameLen > cd.byteLength) throw new ZipError("This zip is damaged.");
    const name = decodeName(new Uint8Array(cd.buffer, cd.byteOffset + p + 46, nameLen));
    p += 46 + nameLen + extraLen + commentLen;
    if (skipped(name)) continue;
    if (flags & 0x1) {
      throw new ZipError(`${name} is password-protected. Zip the photos without a password.`);
    }
    if (compressedSize === 0xffffffff || size === 0xffffffff || localOffset === 0xffffffff) {
      throw new ZipError("This zip uses the ZIP64 format, which can't be read here. Zip fewer or smaller files.");
    }
    if (method !== 0 && method !== 8) {
      throw new ZipError(`${name} is compressed in a way that can't be read here. Use a standard zip.`);
    }
    out.push({ name, method, compressedSize, size, localOffset });
  }
  return out;
}

async function inflate(data: Blob, limit: number, name: string): Promise<Blob> {
  if (typeof DecompressionStream === "undefined") {
    throw new ZipError("This browser can't open zip files. Pick the photos themselves instead.");
  }
  const stream = data.stream().pipeThrough(new DecompressionStream("deflate-raw"));
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  for (;;) {
    let step: ReadableStreamReadResult<Uint8Array>;
    try {
      step = await reader.read();
    } catch {
      throw new ZipError(`${name} in the zip is damaged.`);
    }
    if (step.done) break;
    total += step.value.byteLength;
    if (total > limit) {
      await reader.cancel().catch(() => undefined);
      throw new ZipError(`${name} expands to more than the zip says. The zip may be unsafe.`);
    }
    chunks.push(step.value);
  }
  return new Blob(chunks as BlobPart[], { type: mimeOf(name) });
}

/** The files in a zip (directories, `__MACOSX/` and dot-files left out). */
export async function readZip(zip: Blob): Promise<ZipEntry[]> {
  const entries = await centralDirectory(zip);
  const declared = entries.reduce((sum, e) => sum + e.size, 0);
  if (declared > MAX_TOTAL_BYTES) {
    throw new ZipError(
      `This zip expands to ${(declared / 1024 / 1024).toFixed(0)} MB; the most is ${MAX_TOTAL_BYTES / 1024 / 1024} MB.`,
    );
  }
  return entries.map((entry) => ({
    name: entry.name,
    size: entry.size,
    async read(): Promise<Blob> {
      const local = await bytes(zip, entry.localOffset, entry.localOffset + 30);
      if (local.byteLength < 30 || local.getUint32(0, true) !== SIG_LOCAL) {
        throw new ZipError(`${entry.name} in the zip is damaged.`);
      }
      const start = entry.localOffset + 30 + local.getUint16(26, true) + local.getUint16(28, true);
      const end = start + entry.compressedSize;
      if (end > zip.size) throw new ZipError(`${entry.name} in the zip is damaged.`);
      const data = zip.slice(start, end);
      if (entry.method === 0) {
        if (entry.compressedSize !== entry.size) {
          throw new ZipError(`${entry.name} in the zip is damaged.`);
        }
        return new Blob([data], { type: mimeOf(entry.name) });
      }
      return inflate(data, entry.size, entry.name);
    },
  }));
}

/** True when a picked file looks like a zip (by name or type). */
export function isZipFile(file: { name: string; type: string }): boolean {
  return /\.zip$/i.test(file.name) || /zip/.test(file.type);
}
