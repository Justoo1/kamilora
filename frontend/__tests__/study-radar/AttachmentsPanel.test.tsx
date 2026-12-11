/**
 * Study documents, against a mocked data layer.
 *
 * The behaviour worth pinning is the versioning: only the current version is
 * listed, uploading the same type again is described as adding a version rather
 * than replacing, and the history of a superseded document is reachable.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AttachmentsPanel } from "@/components/study-radar/AttachmentsPanel";
import * as api from "@/lib/study-radar";
import type { StudyAttachment } from "@/lib/study-radar";
import { makeFullStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchAttachments: jest.fn(),
  fetchAttachmentHistory: jest.fn(),
  uploadAttachment: jest.fn(),
  reviewAttachment: jest.fn(),
  deleteAttachment: jest.fn(),
  downloadAttachment: jest.fn(),
}));

let groups: { app_name: string; permissions: string[] }[] = [];

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "docs@test.com",
        full_name: "Test Document Manager",
        is_admin: false,
        active: true,
        email_verified: true,
        is_locked: false,
        last_login: null,
        profile: null,
        get groups() {
          return groups;
        },
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

function withVerbs(...permissions: string[]) {
  groups = [{ app_name: "study_radar", permissions: ["read", ...permissions] }];
}

function makeAttachment(
  overrides: Partial<StudyAttachment> = {},
): StudyAttachment {
  return {
    id: "att-1",
    study_id: "11111111-1111-1111-1111-111111111111",
    name: "protocol.pdf",
    document_type_code: "protocol",
    version_no: 1,
    supersedes_id: null,
    is_current: true,
    mime_type: "application/pdf",
    size_bytes: 20480,
    uploaded_by_id: "user-1",
    is_reviewed: false,
    reviewed_by_id: null,
    date_reviewed: null,
    outcome_of_review: null,
    costing_value: null,
    is_invoiced: false,
    created_at: "2026-06-15T09:00:00Z",
    ...overrides,
  };
}

const study = makeFullStudy();
const fetchAttachments = api.fetchAttachments as jest.Mock;
const uploadAttachment = api.uploadAttachment as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  withVerbs("manage_attachments", "manage_costing");
  fetchAttachments.mockResolvedValue([]);
  (api.fetchAttachmentHistory as jest.Mock).mockResolvedValue([]);
});

describe("AttachmentsPanel", () => {
  it("says every version is kept when there is nothing yet", async () => {
    render(<AttachmentsPanel study={study} />);
    expect(await screen.findByText(/no documents yet/i)).toBeInTheDocument();
    expect(screen.getByText(/with every version kept/i)).toBeInTheDocument();
  });

  it("lists a document with its type, version and size", async () => {
    fetchAttachments.mockResolvedValue([makeAttachment()]);
    render(<AttachmentsPanel study={study} />);

    const row = (await screen.findByText("protocol.pdf")).closest("tr")!;
    expect(within(row).getByText("Protocol")).toBeInTheDocument();
    expect(within(row).getByText("v1")).toBeInTheDocument();
    expect(within(row).getByText("20 KB")).toBeInTheDocument();
  });

  it("offers history only on a document that has more than one version", async () => {
    fetchAttachments.mockResolvedValue([makeAttachment()]);
    render(<AttachmentsPanel study={study} />);
    await screen.findByText("protocol.pdf");
    expect(screen.queryByRole("button", { name: /history/i })).not.toBeInTheDocument();
  });

  it("reaches the history of a superseded document", async () => {
    fetchAttachments.mockResolvedValue([
      makeAttachment({ version_no: 3, supersedes_id: "att-prev" }),
    ]);
    (api.fetchAttachmentHistory as jest.Mock).mockResolvedValue([
      makeAttachment({ id: "att-3", version_no: 3, is_current: true }),
      makeAttachment({ id: "att-2", version_no: 2, is_current: false }),
      makeAttachment({ id: "att-1", version_no: 1, is_current: false }),
    ]);
    render(<AttachmentsPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /history/i }));
    // Superseded versions still download — that is why they are kept.
    expect(await screen.findByText(/v2 —/)).toBeInTheDocument();
    expect(screen.getByText(/v1 —/)).toBeInTheDocument();
    expect(
      screen.getByText(/being able to read what the document used to say/i),
    ).toBeInTheDocument();
  });

  // ── Uploading ──────────────────────────────────────────────────────────────

  it("warns before replacing the current version of a type", async () => {
    // Said before the upload, not after: somebody expecting to add a second
    // protocol should know this replaces the current one.
    fetchAttachments.mockResolvedValue([makeAttachment()]);
    render(<AttachmentsPanel study={study} />);

    fireEvent.click(
      await screen.findByRole("button", { name: /upload a document/i }),
    );
    expect(
      screen.getByText(/this becomes the current protocol/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /upload new version/i }),
    ).toBeInTheDocument();
  });

  it("does not warn for a type the study does not have yet", async () => {
    fetchAttachments.mockResolvedValue([makeAttachment()]);
    render(<AttachmentsPanel study={study} />);

    fireEvent.click(
      await screen.findByRole("button", { name: /upload a document/i }),
    );
    fireEvent.change(screen.getByLabelText(/document type/i), {
      target: { value: "report" },
    });
    expect(
      screen.queryByText(/this becomes the current report/i),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^upload$/i })).toBeInTheDocument();
  });

  it("will not upload without a file", async () => {
    render(<AttachmentsPanel study={study} />);
    fireEvent.click(
      await screen.findByRole("button", { name: /upload a document/i }),
    );
    expect(screen.getByRole("button", { name: /^upload$/i })).toBeDisabled();
  });

  it("sends the file and its document type", async () => {
    uploadAttachment.mockResolvedValue(makeAttachment());
    render(<AttachmentsPanel study={study} />);
    fireEvent.click(
      await screen.findByRole("button", { name: /upload a document/i }),
    );

    const file = new File(["protocol bytes"], "protocol.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(screen.getByLabelText(/^file/i), {
      target: { files: [file] },
    });
    fireEvent.click(screen.getByRole("button", { name: /^upload$/i }));

    await waitFor(() => expect(uploadAttachment).toHaveBeenCalled());
    expect(uploadAttachment.mock.calls[0][1]).toEqual(
      expect.objectContaining({ document_type_code: "protocol", file }),
    );
  });

  // ── Review ─────────────────────────────────────────────────────────────────

  it("shows a reviewed costing with its value", async () => {
    fetchAttachments.mockResolvedValue([
      makeAttachment({
        document_type_code: "costing",
        name: "quote.pdf",
        is_reviewed: true,
        costing_value: "12000.00",
        reviewed_by_id: "user-2",
        date_reviewed: "2026-06-15",
      }),
    ]);
    render(<AttachmentsPanel study={study} />);

    const row = (await screen.findByText("quote.pdf")).closest("tr")!;
    expect(within(row).getByText("$12,000.00")).toBeInTheDocument();
    // Already reviewed, so neither reviewing again nor deleting is offered.
    expect(within(row).queryByRole("button", { name: /review/i })).not.toBeInTheDocument();
    expect(
      within(row).queryByRole("button", { name: /delete document/i }),
    ).not.toBeInTheDocument();
  });

  it("requires an outcome before a review can be recorded", async () => {
    fetchAttachments.mockResolvedValue([
      makeAttachment({ document_type_code: "costing" }),
    ]);
    render(<AttachmentsPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /review/i }));
    const submit = screen.getByRole("button", { name: /record review/i });
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/outcome/i), {
      target: { value: "Priced and accepted" },
    });
    expect(submit).toBeEnabled();
  });

  // ── Permissions ────────────────────────────────────────────────────────────

  it("lets a reader download without uploading", async () => {
    withVerbs();
    fetchAttachments.mockResolvedValue([makeAttachment()]);
    render(<AttachmentsPanel study={study} />);

    expect(await screen.findByRole("button", { name: /download/i })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /upload a document/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /delete document/i }),
    ).not.toBeInTheDocument();
  });

  it("offers the costing review only to someone who prices work", async () => {
    // The person who files documents is rarely the person who prices them.
    withVerbs("manage_attachments");
    fetchAttachments.mockResolvedValue([
      makeAttachment({ document_type_code: "costing" }),
    ]);
    render(<AttachmentsPanel study={study} />);

    expect(
      await screen.findByRole("button", { name: /upload a document/i }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /review/i })).not.toBeInTheDocument();
  });
});
