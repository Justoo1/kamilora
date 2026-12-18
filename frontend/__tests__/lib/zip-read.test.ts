/** @jest-environment node */

/**
 * The dependency-free zip reader behind the bulk photo upload: stored and
 * deflated entries, what it skips, and what it refuses (ZIP64, passwords,
 * other methods, too many files, zip bombs).
 */

import { deflateRawSync } from "zlib";

import { MAX_ENTRIES, ZipError, isZipFile, readZip } from "@/lib/zip-read";

interface Spec {
  name: string;
  data: Buffer;
  method?: 0 | 8;
  flags?: number;
  /** Lie about the expanded size (a zip bomb declares little). */
  declaredSize?: number;
}

/** A minimal zip writer: local headers, central directory, EOCD. */
function makeZip(specs: Spec[], opts: { countOverride?: number; zip64Locator?: boolean } = {}): Blob {
  const parts: Buffer[] = [];
  const central: Buffer[] = [];
  let offset = 0;
  for (const s of specs) {
    const method = s.method ?? 8;
    const body = method === 8 ? deflateRawSync(s.data) : s.data;
    const name = Buffer.from(s.name, "utf8");
    const size = s.declaredSize ?? s.data.length;
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE((s.flags ?? 0) | 0x800, 6);
    local.writeUInt16LE(method, 8);
    local.writeUInt32LE(body.length, 18);
    local.writeUInt32LE(size, 22);
    local.writeUInt16LE(name.length, 26);
    local.writeUInt16LE(0, 28);
    parts.push(local, name, body);
    const cd = Buffer.alloc(46);
    cd.writeUInt32LE(0x02014b50, 0);
    cd.writeUInt16LE(20, 4);
    cd.writeUInt16LE(20, 6);
    cd.writeUInt16LE((s.flags ?? 0) | 0x800, 8);
    cd.writeUInt16LE(method, 10);
    cd.writeUInt32LE(body.length, 20);
    cd.writeUInt32LE(size, 24);
    cd.writeUInt16LE(name.length, 28);
    cd.writeUInt32LE(offset, 42);
    central.push(cd, name);
    offset += 30 + name.length + body.length;
  }
  const cdBuf = Buffer.concat(central);
  const tail: Buffer[] = [];
  if (opts.zip64Locator) {
    const loc = Buffer.alloc(20);
    loc.writeUInt32LE(0x07064b50, 0);
    tail.push(loc);
  }
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  const count = opts.countOverride ?? specs.length;
  eocd.writeUInt16LE(count, 8);
  eocd.writeUInt16LE(count, 10);
  eocd.writeUInt32LE(cdBuf.length, 12);
  eocd.writeUInt32LE(offset, 16);
  return new Blob([Buffer.concat([...parts, cdBuf, ...tail, eocd])]);
}

const text = async (b: Blob) => Buffer.from(await b.arrayBuffer()).toString("utf8");

describe("readZip", () => {
  it("reads stored and deflated entries and skips folders, __MACOSX and dot-files", async () => {
    const zip = makeZip([
      { name: "Primary 3A/", data: Buffer.alloc(0), method: 0 },
      { name: "Primary 3A/STU00042.jpg", data: Buffer.from("jpeg-bytes ".repeat(50)) },
      { name: "STU00043.PNG", data: Buffer.from("png-bytes"), method: 0 },
      { name: "__MACOSX/Primary 3A/._STU00042.jpg", data: Buffer.from("junk") },
      { name: ".DS_Store", data: Buffer.from("junk"), method: 0 },
    ]);
    const entries = await readZip(zip);
    expect(entries.map((e) => e.name)).toEqual(["Primary 3A/STU00042.jpg", "STU00043.PNG"]);
    const first = await entries[0].read();
    expect(first.type).toBe("image/jpeg");
    expect(await text(first)).toBe("jpeg-bytes ".repeat(50));
    const second = await entries[1].read();
    expect(second.type).toBe("image/png");
    expect(await text(second)).toBe("png-bytes");
    expect(entries[0].size).toBe(550);
  });

  it("refuses what isn't a zip", async () => {
    await expect(readZip(new Blob(["hello"]))).rejects.toThrow(ZipError);
    await expect(readZip(new Blob(["x".repeat(100)]))).rejects.toThrow("isn't a zip file");
  });

  it("refuses password-protected entries, other methods and ZIP64", async () => {
    await expect(
      readZip(makeZip([{ name: "a.jpg", data: Buffer.from("x"), flags: 0x1 }])),
    ).rejects.toThrow("password-protected");
    const bzip = makeZip([{ name: "a.jpg", data: Buffer.from("x"), method: 0 }]);
    // Patch the method in the central directory to 12 (bzip2).
    const buf = Buffer.from(await bzip.arrayBuffer());
    const cdAt = buf.indexOf(Buffer.from([0x50, 0x4b, 0x01, 0x02]));
    buf.writeUInt16LE(12, cdAt + 10);
    await expect(readZip(new Blob([buf]))).rejects.toThrow("compressed in a way");
    await expect(
      readZip(makeZip([{ name: "a.jpg", data: Buffer.from("x") }], { zip64Locator: true })),
    ).rejects.toThrow("ZIP64");
  });

  it("refuses too many files", async () => {
    await expect(
      readZip(makeZip([{ name: "a.jpg", data: Buffer.from("x") }], { countOverride: MAX_ENTRIES + 1 })),
    ).rejects.toThrow(`the most is ${MAX_ENTRIES}`);
  });

  it("refuses a zip whose declared total is too large", async () => {
    const zip = makeZip([
      { name: "a.jpg", data: Buffer.from("x"), declaredSize: 400 * 1024 * 1024 },
      { name: "b.jpg", data: Buffer.from("y"), declaredSize: 400 * 1024 * 1024 },
    ]);
    await expect(readZip(zip)).rejects.toThrow("the most is 500 MB");
  });

  it("stops an entry that inflates past its declared size", async () => {
    const zip = makeZip([{ name: "bomb.jpg", data: Buffer.alloc(200_000), declaredSize: 10 }]);
    const [entry] = await readZip(zip);
    await expect(entry.read()).rejects.toThrow("expands to more than the zip says");
  });
});

describe("isZipFile", () => {
  it("knows a zip by name or type", () => {
    expect(isZipFile({ name: "photos.ZIP", type: "" })).toBe(true);
    expect(isZipFile({ name: "x", type: "application/x-zip-compressed" })).toBe(true);
    expect(isZipFile({ name: "a.jpg", type: "image/jpeg" })).toBe(false);
  });
});
