/**
 * The applications list (`/admissions/applications`) against a mocked data
 * layer: rows show labels, not codes; the search, the status tab, the filters
 * and the sorted column go to the server and into the URL; ticked rows have
 * their status changed or are deleted together, and what the server refused
 * is listed with its reason; each right shows only what it allows.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ApplicationListContent } from "@/components/admissions/ApplicationListContent";
import * as api from "@/lib/admissions";
import type { ApplicationListItem } from "@/lib/admissions";
import { toast } from "@/lib/toast";

const PERMS = new Set<string>();
const mockSearchParams = new URLSearchParams();
const push = jest.fn();

jest.mock("@/lib/admissions", () => ({
  ...jest.requireActual("@/lib/admissions"),
  fetchApplications: jest.fn(),
  fetchStatusCounts: jest.fn(),
  fetchOptions: jest.fn(),
  bulkChangeStatus: jest.fn(),
  bulkDeleteApplications: jest.fn(),
  changeStatus: jest.fn(),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({}),
  usePathname: () => "/admissions/applications",
  useSearchParams: () => mockSearchParams,
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "Africa/Accra" },
    formatDate: (iso: string) => `d:${iso}`,
    formatDateTime: (iso: string) => `dt:${iso}`,
  }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { is_admin: false, groups: [] } } }),
}));
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: PERMS.has("read"),
    canCreate: PERMS.has("create"),
    canUpdate: PERMS.has("update"),
    canDelete: PERMS.has("delete"),
    canSeePersonalData: false,
    has: (action: string) => PERMS.has(action),
  }),
}));

const fetchApplications = api.fetchApplications as jest.Mock;
const fetchStatusCounts = api.fetchStatusCounts as jest.Mock;
const bulkChangeStatus = api.bulkChangeStatus as jest.Mock;
const bulkDeleteApplications = api.bulkDeleteApplications as jest.Mock;

const GRADE_1 = "11111111-1111-4111-8111-111111111111";
const GRADE_2 = "22222222-2222-4222-8222-222222222222";

function application(overrides: Partial<ApplicationListItem>): ApplicationListItem {
  return {
    id: "a1",
    reference: "ADM-2026-0001",
    status: "under_review",
    source: "online",
    child_name: "Ama Mensah",
    date_of_birth: "2019-04-02",
    grade_level: { id: GRADE_1, name: "Grade 1" },
    intake_label: null,
    guardian_name: "Efua Mensah",
    contact_email: "efua@example.com",
    contact_phone: "0240000001",
    document_count: 2,
    fee_state: "not_required",
    fee_amount: null,
    created_at: "2026-03-01T09:00:00Z",
    status_changed_at: null,
    ...overrides,
  };
}

const openStatusDialog = async () => {
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  fireEvent.click(screen.getByLabelText("Select every application on this page"));
  fireEvent.click(screen.getByRole("button", { name: "Change status" }));
  return screen.getByRole("dialog");
};

beforeEach(() => {
  jest.clearAllMocks();
  window.history.replaceState(null, "", "/");
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  PERMS.clear();
  ["read", "create", "update", "delete", "decide", "enrol"].forEach((p) => PERMS.add(p));
  fetchApplications.mockResolvedValue({
    items: [
      application({}),
      application({
        id: "a2",
        reference: "ADM-2026-0002",
        status: "waitlisted",
        source: "office",
        child_name: "Kofi Owusu",
        guardian_name: null,
        contact_email: null,
        contact_phone: null,
        document_count: 0,
        grade_level: { id: GRADE_2, name: "Grade 2" },
        created_at: "2026-03-05T09:00:00Z",
      }),
    ],
    total: 2,
    page: 1,
    size: 25,
    pages: 1,
  });
  fetchStatusCounts.mockResolvedValue([
    { status: "under_review", count: 4 },
    { status: "waitlisted", count: 1 },
  ]);
  (api.fetchOptions as jest.Mock).mockResolvedValue({
    grade_levels: [
      { id: GRADE_1, name: "Grade 1" },
      { id: GRADE_2, name: "Grade 2" },
    ],
    academic_years: [],
    current_year_id: null,
  });
});

it("shows each application with labels, dates in the company format and a link to it", async () => {
  render(<ApplicationListContent />);
  const row = (await screen.findByText("Ama Mensah")).closest("tr")!;
  expect(screen.getByRole("heading", { name: "Applications" })).toBeInTheDocument();
  expect(within(row).getByText("ADM-2026-0001")).toBeInTheDocument();
  expect(within(row).getByRole("link", { name: "Ama Mensah" })).toHaveAttribute("href", "/admissions/applications/a1");
  expect(within(row).getByText("d:2019-04-02")).toBeInTheDocument();
  expect(within(row).getByText("Grade 1")).toBeInTheDocument();
  expect(within(row).getByText("Efua Mensah")).toBeInTheDocument();
  expect(within(row).getByTitle("0240000001 · efua@example.com")).toBeInTheDocument();
  expect(within(row).getByText("Under review")).toBeInTheDocument();
  expect(within(row).getByText("d:2026-03-01T09:00:00Z")).toBeInTheDocument();
  expect(within(row).getByTitle("2 documents")).toBeInTheDocument();
  // Labels, never the stored codes (CB-17).
  expect(within(row).queryByText("under_review")).not.toBeInTheDocument();

  const second = screen.getByText("Kofi Owusu").closest("tr")!;
  expect(within(second).getByText("Waiting list")).toBeInTheDocument();
  expect(within(second).queryByText("waitlisted")).not.toBeInTheDocument();
  expect(within(second).getByText("Not given")).toBeInTheDocument();
  expect(within(second).queryByTitle(/document/)).not.toBeInTheDocument();
});

it("shows every status as a tab with its count, zeros included", async () => {
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  const tabs = within(screen.getByRole("group", { name: "Status" }));
  await waitFor(() => expect(tabs.getByRole("button", { name: /^All\s?5$/ })).toBeInTheDocument());
  expect(tabs.getAllByRole("button").map((b) => b.textContent)).toEqual([
    "All5",
    "Submitted0",
    "Under review4",
    "Offered0",
    "Waiting list1",
    "Declined0",
    "Withdrawn0",
    "Enrolled0",
  ]);
  expect(tabs.getByRole("button", { name: /^All\s?5$/ })).toHaveAttribute("aria-pressed", "true");
});

it("sends the search, filters, sort and page from the URL with the request", async () => {
  mockSearchParams.set("q", "mensah");
  mockSearchParams.set("status", "offered");
  mockSearchParams.set("grade_level_id", GRADE_1);
  mockSearchParams.set("source", "office");
  mockSearchParams.set("sort", "created_at");
  mockSearchParams.set("dir", "desc");
  mockSearchParams.set("page", "2");
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  expect(fetchApplications).toHaveBeenCalledWith({
    q: "mensah",
    status: "offered",
    grade_level_id: GRADE_1,
    source: "office",
    sort: "-created_at",
    page: 2,
    size: 25,
  });
  expect(screen.getByRole("button", { name: /^Offered/ })).toHaveAttribute("aria-pressed", "true");
});

it("ignores a filter value in the URL that is not a real choice", async () => {
  mockSearchParams.set("status", "deleted");
  mockSearchParams.set("source", "fax");
  mockSearchParams.set("grade_level_id", "not-an-id");
  mockSearchParams.set("view", "calendar");
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  expect(fetchApplications).toHaveBeenCalledWith(
    expect.objectContaining({ status: undefined, source: undefined, grade_level_id: undefined, sort: undefined }),
  );
});

it("puts the search, the status tab and the filters into the request and the URL", async () => {
  mockSearchParams.set("page", "3");
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");

  const search = screen.getByLabelText("Search applications");
  expect(search).toHaveAttribute("maxLength", "200");
  fireEvent.change(search, { target: { value: "owusu" } });
  await waitFor(() =>
    expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ q: "owusu", page: 1 })),
  );
  expect(window.location.search).toContain("q=owusu");

  fireEvent.click(screen.getByRole("button", { name: /^Waiting list/ }));
  await waitFor(() =>
    expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ status: "waitlisted", q: "owusu" })),
  );
  expect(window.location.search).toContain("status=waitlisted");

  fireEvent.change(screen.getByLabelText("Source"), { target: { value: "online" } });
  await waitFor(() => expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ source: "online" })));
  expect(window.location.search).toContain("source=online");

  fireEvent.click(screen.getByRole("button", { name: "All grade levels" }));
  fireEvent.mouseDown(await screen.findByText("Grade 2", { selector: "li span" }));
  await waitFor(() =>
    expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ grade_level_id: GRADE_2 })),
  );
  expect(window.location.search).toContain(`grade_level_id=${GRADE_2}`);

  fireEvent.click(within(screen.getByRole("group", { name: "Status" })).getByRole("button", { name: /^All/ }));
  await waitFor(() => expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ status: undefined })));
  expect(window.location.search).not.toContain("status=");
});

it("offers the source filter by its labels", async () => {
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  expect(within(screen.getByLabelText("Source")).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "All sources",
    "Online",
    "Entered by the office",
  ]);
});

it("sorts by a heading on the server: ascending, then descending", async () => {
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ sort: undefined }));
  const head = within(screen.getByRole("table").querySelector("thead")!);

  fireEvent.click(head.getByRole("button", { name: /^Reference/ }));
  await waitFor(() => expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ sort: "reference" })));
  expect(window.location.search).toContain("sort=reference");

  fireEvent.click(head.getByRole("button", { name: /^Reference/ }));
  await waitFor(() => expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ sort: "-reference" })));
  expect(window.location.search).toContain("dir=desc");

  for (const [heading, key] of [
    ["Child", "child_name"],
    ["Date of birth", "date_of_birth"],
    ["Applying for", "grade_level"],
    ["Guardian", "guardian_name"],
    ["Status", "status"],
    ["Received", "created_at"],
  ]) {
    fireEvent.click(head.getByRole("button", { name: new RegExp(`^${heading}`) }));
    await waitFor(() => expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ sort: key })));
  }
});

it("changes the status of the ticked applications and says how many changed", async () => {
  bulkChangeStatus.mockResolvedValue({ done: 2, failed: [] });
  const dialog = await openStatusDialog();
  expect(bulkChangeStatus).not.toHaveBeenCalled();
  expect(within(dialog).getByRole("button", { name: "Change status" })).toBeDisabled();
  expect(within(dialog).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Choose a status",
    "Under review",
    "Offered",
    "Waiting list",
    "Declined",
    "Withdrawn",
  ]);
  expect(within(dialog).getByLabelText("Reason (optional)")).toBeInTheDocument();

  fireEvent.change(within(dialog).getByLabelText(/New status/), { target: { value: "declined" } });
  const note = within(dialog).getByLabelText("Message to the family (optional)");
  expect(note).toHaveAttribute("maxLength", "1000");
  expect(within(dialog).getByText(/The family is emailed about this if that notification is switched on/)).toBeInTheDocument();
  fireEvent.change(note, { target: { value: "  The class is full.  " } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));

  await waitFor(() => expect(bulkChangeStatus).toHaveBeenCalledWith(["a1", "a2"], "declined", "The class is full."));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(toast).toHaveBeenCalledWith("2 changed", "success");
  // The selection is cleared, so the bulk bar is gone.
  expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument();
  expect(screen.getByLabelText("Select Ama Mensah")).not.toBeChecked();
});

it("keeps the dialog open to list what a bulk status change refused, with the reasons", async () => {
  bulkChangeStatus.mockResolvedValue({
    done: 1,
    failed: [{ id: "a2", label: "ADM-2026-0002 Kofi Owusu", reason: "It is already under review." }],
  });
  const dialog = await openStatusDialog();
  fireEvent.change(within(dialog).getByLabelText(/New status/), { target: { value: "under_review" } });
  expect(within(dialog).getByLabelText("Reason (optional)")).toBeInTheDocument();
  expect(within(dialog).getByText("Needed for applications whose status is Declined or Withdrawn.")).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));

  await waitFor(() => expect(bulkChangeStatus).toHaveBeenCalledWith(["a1", "a2"], "under_review", null));
  const result = await screen.findByRole("dialog");
  expect(await within(result).findByText("1 changed. 1 could not be changed:")).toBeInTheDocument();
  expect(within(result).getByText("ADM-2026-0002 Kofi Owusu")).toBeInTheDocument();
  expect(within(result).getByText(/It is already under review\./)).toBeInTheDocument();
  expect(toast).toHaveBeenCalledWith("1 changed", "success");

  fireEvent.click(within(result).getByRole("button", { name: "Done" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("shows the error inside the dialog when the status change fails", async () => {
  bulkChangeStatus.mockRejectedValue(new Error("The connection was lost."));
  const dialog = await openStatusDialog();
  fireEvent.change(within(dialog).getByLabelText(/New status/), { target: { value: "withdrawn" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));
  expect(await within(dialog).findByText("The connection was lost.")).toBeInTheDocument();
  expect(toast).not.toHaveBeenCalled();
});

it("deletes the ticked applications after a confirmation", async () => {
  bulkDeleteApplications.mockResolvedValue({ done: 2, failed: [] });
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument();

  fireEvent.click(screen.getByLabelText("Select every application on this page"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  expect(screen.getByText("Delete 2 applications?")).toBeInTheDocument();
  expect(bulkDeleteApplications).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
  await waitFor(() => expect(bulkDeleteApplications).toHaveBeenCalledWith(["a1", "a2"]));
  await waitFor(() => expect(screen.queryByText("Delete 2 applications?")).not.toBeInTheDocument());
  expect(toast).toHaveBeenCalledWith("2 applications deleted");
  expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument();
});

it("deletes nothing when the confirmation is cancelled", async () => {
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  fireEvent.click(screen.getByLabelText("Select Ama Mensah"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByText("Delete 1 application?")).not.toBeInTheDocument();
  expect(bulkDeleteApplications).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Delete (1)" })).toBeInTheDocument();
});

it("lists the applications a bulk delete refused, with the reason", async () => {
  bulkDeleteApplications.mockResolvedValue({
    done: 1,
    failed: [
      {
        id: "a2",
        label: "ADM-2026-0002 Kofi Owusu",
        reason: "This application became a student and is part of their record, so it can't be deleted.",
      },
    ],
  });
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  fireEvent.click(screen.getByLabelText("Select every application on this page"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));

  expect(await screen.findByText("1 application deleted. 1 could not be deleted:")).toBeInTheDocument();
  expect(screen.getByText("ADM-2026-0002 Kofi Owusu")).toBeInTheDocument();
  expect(screen.getByText(/This application became a student/)).toBeInTheDocument();
  expect(toast).toHaveBeenCalledWith("1 application deleted");

  fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByText(/could not be deleted/)).not.toBeInTheDocument();
});

it("shows the error inside the dialog when the delete fails", async () => {
  bulkDeleteApplications.mockRejectedValue(new Error("The connection was lost."));
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  fireEvent.click(screen.getByLabelText("Select Ama Mensah"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
  expect(await screen.findByText("The connection was lost.")).toBeInTheDocument();
  expect(screen.getByText("Delete 1 application?")).toBeInTheDocument();
});

it("shows someone who may only read no tick boxes and no actions", async () => {
  PERMS.clear();
  PERMS.add("read");
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  expect(screen.queryByRole("button", { name: /New application/ })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Select Ama Mensah")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Select every application on this page")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Change status" })).not.toBeInTheDocument();
});

it("does not offer decisions or Delete to an officer without those rights", async () => {
  PERMS.clear();
  ["read", "create", "update"].forEach((p) => PERMS.add(p));
  const dialog = await openStatusDialog();
  expect(within(dialog).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Choose a status",
    "Under review",
    "Withdrawn",
  ]);
  expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument();
});

it("refuses the page to someone without the read right", () => {
  PERMS.clear();
  render(<ApplicationListContent />);
  expect(screen.getByText("Access denied")).toBeInTheDocument();
  expect(fetchApplications).not.toHaveBeenCalled();
});

it("goes to the new application form", async () => {
  render(<ApplicationListContent />);
  await screen.findByText("Ama Mensah");
  fireEvent.click(screen.getByRole("button", { name: /New application/ }));
  expect(push).toHaveBeenCalledWith("/admissions/applications/new");
});

it("says so when nothing matches, when there is nothing yet, and when loading fails", async () => {
  fetchApplications.mockResolvedValue({ items: [], total: 0, page: 1, size: 25, pages: 1 });
  const first = render(<ApplicationListContent />);
  expect(await screen.findByText("No applications yet.")).toBeInTheDocument();
  expect(screen.getByText("No applications")).toBeInTheDocument();
  first.unmount();

  mockSearchParams.set("q", "zzz");
  const second = render(<ApplicationListContent />);
  expect(await screen.findByText("No applications match these filters.")).toBeInTheDocument();
  expect(screen.getByText("No matching applications")).toBeInTheDocument();
  second.unmount();

  fetchApplications.mockRejectedValue(new Error("The server could not be reached."));
  render(<ApplicationListContent />);
  expect(await screen.findByText("The server could not be reached.")).toBeInTheDocument();
});
