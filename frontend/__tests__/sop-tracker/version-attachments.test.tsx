/**
 * The files attached to an SOP revision, against a mocked data layer.
 *
 * Pinned: read-only callers see files but no Attach/Remove; an editable
 * revision uploads each picked file and refuses an oversize one before the
 * round trip; removing a carried-forward file says it stays on the earlier
 * revision and goes through a confirmation, never straight to the API.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { VersionAttachments } from "@/components/sop-tracker/VersionAttachments";
import * as api from "@/lib/sop-tracker";
import type { VersionAttachment } from "@/lib/sop-tracker";

jest.mock("@/lib/sop-tracker", () => ({
  ...jest.requireActual("@/lib/sop-tracker"),
  listVersionAttachments: jest.fn(),
  uploadVersionAttachment: jest.fn(),
  deleteVersionAttachment: jest.fn(),
  downloadVersionAttachment: jest.fn(),
}));

jest.mock("@/context/settings-context", () => ({
  useOptionalSettings: () => ({ formatDateTime: () => "15 Jun 2026 09:00" }),
}));

jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

const mocked = api as jest.Mocked<typeof api>;

function makeFile(overrides: Partial<VersionAttachment> = {}): VersionAttachment {
  return {
    id: "att-1",
    version_id: "ver-1",
    name: "AG 008 Study File Checklist_Attachment 1.pdf",
    mime_type: "application/pdf",
    size_bytes: 20480,
    checksum_sha256: null,
    uploaded_by_id: "user-1",
    uploaded_by_name: "Navatha Alugubelly",
    carried_forward: false,
    created_at: "2026-06-15T09:00:00Z",
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
});

it("lists the files read-only without Attach or Remove", async () => {
  mocked.listVersionAttachments.mockResolvedValue([makeFile()]);
  render(<VersionAttachments versionId="ver-1" documentId="doc-1" editable={false} />);

  expect(
    await screen.findByText("AG 008 Study File Checklist_Attachment 1.pdf", { selector: "button" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Download AG 008/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Attach files/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
});

it("shows an empty state when nothing is attached", async () => {
  mocked.listVersionAttachments.mockResolvedValue([]);
  render(<VersionAttachments versionId="ver-1" documentId="doc-1" editable={false} />);
  expect(await screen.findByText("No files attached to this revision.")).toBeInTheDocument();
});

it("uploads each picked file and refuses an oversize one up front", async () => {
  mocked.listVersionAttachments.mockResolvedValue([]);
  mocked.uploadVersionAttachment.mockResolvedValue(makeFile());
  render(<VersionAttachments versionId="ver-1" documentId="doc-1" editable />);
  await screen.findByText("No files attached to this revision.");

  const ok = new File(["%PDF-1.4"], "checklist.pdf", { type: "application/pdf" });
  const huge = new File(["x"], "scan.pdf", { type: "application/pdf" });
  Object.defineProperty(huge, "size", { value: api.MAX_ATTACHMENT_BYTES + 1 });

  fireEvent.change(screen.getByLabelText("Choose PDF files to attach"), {
    target: { files: [ok, huge] },
  });

  await waitFor(() => expect(mocked.uploadVersionAttachment).toHaveBeenCalledTimes(1));
  expect(mocked.uploadVersionAttachment).toHaveBeenCalledWith("ver-1", ok);
  expect(await screen.findByText(/scan\.pdf: File is too large/)).toBeInTheDocument();
});

it("says only PDFs can be attached, and refuses anything else before uploading", async () => {
  mocked.listVersionAttachments.mockResolvedValue([]);
  render(<VersionAttachments versionId="ver-1" documentId="doc-1" editable />);
  expect(await screen.findByText(/Only PDF files can be attached, up to 2 MB each/)).toBeInTheDocument();

  const docx = new File(["PK"], "EMPLOYEES MODULE USER GUIDE.docx", {
    type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  });
  fireEvent.change(screen.getByLabelText("Choose PDF files to attach"), {
    target: { files: [docx] },
  });

  expect(
    await screen.findByText(
      "EMPLOYEES MODULE USER GUIDE.docx: Only PDF files can be attached. This is a .docx file. Save or export it as a PDF and attach that instead.",
    ),
  ).toBeInTheDocument();
  expect(mocked.uploadVersionAttachment).not.toHaveBeenCalled();
});

it("turns a 413 with no message into a plain size message", async () => {
  const { ApiError } = jest.requireActual("@/lib/api-client");
  mocked.listVersionAttachments.mockResolvedValue([]);
  mocked.uploadVersionAttachment.mockRejectedValue(
    new ApiError("Request failed with status 413", 413),
  );
  render(<VersionAttachments versionId="ver-1" documentId="doc-1" editable />);
  await screen.findByText("No files attached to this revision.");

  fireEvent.change(screen.getByLabelText("Choose PDF files to attach"), {
    target: { files: [new File(["%PDF-1.4"], "big scan.pdf", { type: "application/pdf" })] },
  });

  expect(
    await screen.findByText("big scan.pdf: File is too large. The limit is 2 MB."),
  ).toBeInTheDocument();
});

it("confirms before removing, and says a carried-forward file stays on the earlier revision", async () => {
  mocked.listVersionAttachments.mockResolvedValue([makeFile({ carried_forward: true })]);
  mocked.deleteVersionAttachment.mockResolvedValue(undefined);
  render(<VersionAttachments versionId="ver-1" documentId="doc-1" editable />);

  fireEvent.click(await screen.findByRole("button", { name: /Remove AG 008/ }));
  expect(mocked.deleteVersionAttachment).not.toHaveBeenCalled();
  expect(screen.getByText(/stays attached to the earlier revision/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Remove" }));
  await waitFor(() => expect(mocked.deleteVersionAttachment).toHaveBeenCalledWith("att-1"));
});
