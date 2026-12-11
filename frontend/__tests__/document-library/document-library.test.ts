import {
  PREVIEWABLE,
  atLeast,
  fileKind,
  folderPaths,
  formatSize,
  tagColorClass,
  typeProblem,
  TAG_COLORS,
  type FolderNode,
} from "@/lib/document-library";

function folder(id: string, name: string, parent: string | null): FolderNode {
  return {
    id,
    name,
    parent_id: parent,
    level: "read",
    is_system: false,
    inherit_access: parent !== null,
    study_id: null,
  };
}

describe("folderPaths", () => {
  it("joins every folder's ancestors, root first", () => {
    const paths = folderPaths([
      folder("audit", "AUD-2026-0001", "audits"),
      folder("qa", "Quality Assurance", null),
      folder("audits", "Audits", "qa"),
    ]);
    expect(paths.get("audit")).toBe("Quality Assurance / Audits / AUD-2026-0001");
    expect(paths.get("qa")).toBe("Quality Assurance");
  });

  it("starts at the highest folder the caller can see", () => {
    // The parent is not in the tree the API returned.
    const paths = folderPaths([folder("shared", "Shared", "hidden")]);
    expect(paths.get("shared")).toBe("Shared");
  });
});

describe("atLeast", () => {
  it("ranks read < write < manage", () => {
    expect(atLeast("manage", "write")).toBe(true);
    expect(atLeast("write", "write")).toBe(true);
    expect(atLeast("read", "write")).toBe(false);
    expect(atLeast(null, "read")).toBe(false);
  });
});

describe("formatSize", () => {
  it("uses B, KB and MB", () => {
    expect(formatSize(193)).toBe("193 B");
    expect(formatSize(12 * 1024)).toBe("12 KB");
    expect(formatSize(10 * 1024 * 1024)).toBe("10.0 MB");
    expect(formatSize(null)).toBe("—");
  });
});

describe("labels", () => {
  it("names file kinds, not MIME types", () => {
    expect(fileKind("application/pdf")).toBe("PDF");
    expect(fileKind("application/vnd.ms-outlook")).toBe("E-mail");
    expect(fileKind(null)).toBe("—");
  });

  it("falls back to the first colour for an unknown index", () => {
    expect(tagColorClass(null)).toBe(TAG_COLORS[0].className);
    expect(tagColorClass(99)).toBe(TAG_COLORS[0].className);
  });
});

describe("upload types", () => {
  const file = (name: string) => new File(["x"], name);

  it("takes Word, Excel and PDF only", () => {
    for (const name of ["a.pdf", "b.DOCX", "c.doc", "d.xlsx", "e.XLS"]) {
      expect(typeProblem(file(name))).toBeNull();
    }
    expect(typeProblem(file("notes.txt"))).toBe("notes.txt isn't a Word, Excel or PDF file.");
    expect(typeProblem(file("photo.png"))).not.toBeNull();
    expect(typeProblem(file("no-extension"))).not.toBeNull();
  });

  it("previews Word and Excel as well as PDF", () => {
    expect(PREVIEWABLE.has("application/vnd.openxmlformats-officedocument.wordprocessingml.document")).toBe(true);
    expect(PREVIEWABLE.has("application/vnd.ms-excel")).toBe(true);
    expect(PREVIEWABLE.has("application/pdf")).toBe(true);
    expect(PREVIEWABLE.has("text/plain")).toBe(false);
  });
});
