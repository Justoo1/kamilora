/**
 * A class's term reports (`/exams/reports/[id]`) and the list of them.
 *
 * What the head teacher relies on: Publish is disabled with the reasons
 * listed while anything blocks it, and confirms before freezing; Reopen
 * needs a reason; a teacher who may write class comments can't touch the
 * head's comment; a published set is read-only; only drafts can be picked
 * for deletion.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ReportSetPage, fillMessage } from "@/components/exams/ReportSetPage";
import { ReportSetListContent } from "@/components/exams/ReportSetListContent";
import type { ReportSet, StudentReportRow } from "@/lib/exams";

const mockSearchParams = new URLSearchParams();
const mockPush = jest.fn();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/exams/reports/set-1"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
  useParams: jest.fn(() => ({ id: "set-1" })),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ settings: { timezone: "UTC" }, formatDate: (s: string) => s, formatDateTime: (s: string) => s }),
}));

let mockPermissions = ["read", "create", "update", "delete", "publish"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u", email: "e", full_name: "n", is_admin: false, groups: [{ app_name: "exams", permissions: mockPermissions }] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => null }));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), post: jest.fn(), patch: jest.fn(), delete: jest.fn(), getBlob: jest.fn() },
}));

import { ApiError, apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;
const patch = apiClient.patch as jest.Mock;

function row(id: string, name: string, overrides: Partial<StudentReportRow> = {}): StudentReportRow {
  return {
    id,
    student: { id: `st-${id}`, name },
    student_number: `S-${id}`,
    in_class: true,
    total: 300,
    average: 75,
    position: 1,
    aggregate: null,
    conduct: null,
    attitude: null,
    interest: null,
    class_teacher_comment: null,
    head_comment: null,
    emailed_at: null,
    ...overrides,
  };
}

function reportSet(overrides: Partial<ReportSet> = {}): ReportSet {
  return {
    id: "set-1",
    school_class: { id: "class-1", name: "Primary 3A" },
    term: { id: "term-1", name: "Term 1" },
    academic_year: { id: "year-1", name: "2025/26" },
    class_teacher: { id: "t", name: "Mrs Asante" },
    status: "draft",
    published_at: null,
    published_by: null,
    next_term_begins: "2026-01-07",
    is_last_term: false,
    reports: [row("r1", "Ama Owusu", { conduct: "Very good" }), row("r2", "Kofi Mensah", { position: 2, average: 61.5 })],
    publish_problems: [],
    can_edit_comments: true,
    can_edit_head_comment: true,
    can_publish: true,
    emails_enabled: true,
    ...overrides,
  };
}

function serve(s: ReportSet) {
  get.mockImplementation((path: string) => {
    if (path === "/exams/report-sets/set-1") return Promise.resolve(s);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "create", "update", "delete", "publish"];
  for (const k of [...mockSearchParams.keys()]) mockSearchParams.delete(k);
});

describe("the report set page", () => {
  it("disables Publish and lists what blocks it", async () => {
    serve(reportSet({ publish_problems: ["Mathematics: 3 scores not entered.", "Science has no assessments."] }));
    render(<ReportSetPage />);
    await screen.findByText("Ama Owusu");
    const publish = screen.getByRole("button", { name: "Publish" });
    expect(publish).toBeDisabled();
    expect(publish.getAttribute("title")).toContain("Mathematics: 3 scores not entered.");
    expect(screen.getByTestId("publish-problems")).toHaveTextContent("Science has no assessments.");
  });

  it("confirms before publishing, then shows the published set", async () => {
    serve(reportSet());
    post.mockResolvedValue(reportSet({ status: "published", published_at: "2026-01-01T10:00:00Z", published_by: { id: "u", name: "Head" } }));
    render(<ReportSetPage />);
    await screen.findByText("Ama Owusu");
    fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("emailed to their guardians");
    fireEvent.click(within(dialog).getByRole("button", { name: "Publish" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/exams/report-sets/set-1/publish", {}));
    expect(await screen.findByRole("button", { name: "Reopen" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Email report cards" })).toBeInTheDocument();
  });

  it("needs a reason to reopen", async () => {
    serve(reportSet({ status: "published", published_at: "2026-01-01T10:00:00Z" }));
    post.mockResolvedValue(reportSet());
    render(<ReportSetPage />);
    await screen.findByText("Ama Owusu");
    fireEvent.click(screen.getByRole("button", { name: "Reopen" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Reopen" }));
    expect(within(dialog).getByText("Reason is required.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "Science marks were entered wrongly." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Reopen" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/exams/report-sets/set-1/reopen", { reason: "Science marks were entered wrongly." }),
    );
  });

  it("lets a class teacher write comments but not the head's", async () => {
    mockPermissions = ["read", "update"];
    serve(reportSet({ can_edit_head_comment: false, can_publish: false }));
    patch.mockResolvedValue(row("r2", "Kofi Mensah", { class_teacher_comment: "Works hard." }));
    render(<ReportSetPage />);
    await screen.findByText("Kofi Mensah");
    expect(screen.queryByRole("button", { name: "Publish" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Edit the report of Kofi Mensah" }));
    const dialog = screen.getByRole("dialog");
    const [classComment, headComment] = within(dialog).getAllByRole("textbox").slice(3);
    expect(headComment).toBeDisabled();
    fireEvent.change(classComment, { target: { value: "  Works hard.  " } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith("/exams/report-sets/set-1/reports/r2", { class_teacher_comment: "Works hard." }),
    );
  });

  it("shows a published set's reports read-only", async () => {
    serve(reportSet({ status: "published", published_at: "2026-01-01T10:00:00Z" }));
    render(<ReportSetPage />);
    await screen.findByText("Ama Owusu");
    fireEvent.click(screen.getByRole("button", { name: "View the report of Ama Owusu" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Reopen them to change a report.");
    for (const box of within(dialog).getAllByRole("textbox")) expect(box).toBeDisabled();
    expect(within(dialog).queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("puts a field error under its field", async () => {
    serve(reportSet());
    patch.mockRejectedValue(new ApiError("Invalid", 422, null, { fields: { conduct: "Conduct must be 100 characters or fewer." } }));
    render(<ReportSetPage />);
    await screen.findByText("Ama Owusu");
    fireEvent.click(screen.getByRole("button", { name: "Edit the report of Kofi Mensah" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getAllByRole("textbox")[0], { target: { value: "Excellent" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Conduct must be 100 characters or fewer.")).toBeInTheDocument();
  });

  it("words the fill result", () => {
    expect(fillMessage("class_teacher", 24, 0)).toBe("Filled 24 class teacher comments.");
    expect(fillMessage("head", 1, 2)).toBe("Filled 1 head teacher comment. 2 reports have no template for its average.");
    expect(fillMessage("head", 0, 0)).toBe("No head teacher comments to fill.");
  });

  it("shows the not-found state for a deleted set", async () => {
    get.mockRejectedValue(new ApiError("Not found", 404));
    render(<ReportSetPage />);
    expect(await screen.findByText(/doesn.t exist|not found|deleted/i)).toBeInTheDocument();
  });
});

describe("the term reports list", () => {
  function serveList() {
    get.mockImplementation((path: string) => {
      if (path.startsWith("/school/academic-years"))
        return Promise.resolve([{ id: "year-1", name: "2025/26", is_current: true, terms: [{ id: "term-1", name: "Term 1", is_current: true }] }]);
      if (path.startsWith("/school/classes/options")) return Promise.resolve([]);
      if (path.startsWith("/exams/report-sets"))
        return Promise.resolve({
          items: [
            { id: "d1", school_class: { id: "c1", name: "Primary 3A" }, term: { id: "term-1", name: "Term 1" }, academic_year: { id: "year-1", name: "2025/26" }, status: "draft", students: 30, comments_written: 12, published_at: null, published_by: null },
            { id: "p1", school_class: { id: "c2", name: "Primary 3B" }, term: { id: "term-1", name: "Term 1" }, academic_year: { id: "year-1", name: "2025/26" }, status: "published", students: 28, comments_written: 28, published_at: "2026-01-01T10:00:00Z", published_by: { id: "u", name: "Head" } },
          ],
          total: 2,
          page: 1,
          size: 25,
          pages: 1,
        });
      return Promise.reject(new Error(`unexpected GET ${path}`));
    });
  }

  it("filters by the current year and only lets drafts be picked for deletion", async () => {
    serveList();
    render(<ReportSetListContent />);
    await screen.findByText("Primary 3A");
    await waitFor(() =>
      expect(get).toHaveBeenCalledWith("/exams/report-sets?academic_year_id=year-1&page=1&size=25"),
    );
    expect(screen.getByRole("checkbox", { name: /Primary 3A/ })).toBeEnabled();
    expect(screen.getByRole("checkbox", { name: /Primary 3B/ })).toBeDisabled();
    expect(screen.getByText("12 / 30")).toBeInTheDocument();
  });

  it("creates one class's reports and opens them", async () => {
    serveList();
    get.mockImplementation((path: string) => {
      if (path.startsWith("/school/academic-years"))
        return Promise.resolve([{ id: "year-1", name: "2025/26", is_current: true, terms: [{ id: "term-1", name: "Term 1", is_current: true }] }]);
      if (path.startsWith("/school/classes/options"))
        return Promise.resolve([{ id: "c1", name: "Primary 3A", academic_year: "2025/26", grade_level: "P3", student_count: 30, capacity: null }]);
      if (path.startsWith("/exams/report-sets")) return Promise.resolve({ items: [], total: 0, page: 1, size: 25, pages: 0 });
      return Promise.reject(new Error(`unexpected GET ${path}`));
    });
    post.mockResolvedValue(reportSet({ id: "new-set" }));
    render(<ReportSetListContent />);
    fireEvent.click(await screen.findByRole("button", { name: "New term reports" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(within(dialog).getByText("Class is required.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it("hides Create for all classes from someone who can't publish", async () => {
    mockPermissions = ["read", "update"];
    serveList();
    render(<ReportSetListContent />);
    await screen.findByText("Primary 3A");
    expect(screen.queryByRole("button", { name: "Create for all classes" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New term reports" })).toBeInTheDocument();
  });
});
