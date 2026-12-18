/**
 * The applications board (`/admissions/applications?view=board`) against a
 * mocked data layer: a column per status with its count, its own cards and
 * "Show more"; the page's search and filters apply; a card moves through its
 * "Move to…" list, with a note asked for where one is needed; a move the rules
 * or the user's rights don't allow is refused with the reason; ticked cards use
 * the same bulk bar as the list.
 *
 * Dragging itself is not simulated: the drop handler the board gives the drag
 * library is called directly.
 */

import type { ComponentProps } from "react";
import type { DndContext } from "@dnd-kit/core";

import { act, fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ApplicationListContent } from "@/components/admissions/ApplicationListContent";
import { TRANSITIONS, allowedMoves, moveProblem } from "@/components/admissions/shared";
import * as api from "@/lib/admissions";
import type { ApplicationFilters, ApplicationListItem, ApplicationStatus } from "@/lib/admissions";
import { toast } from "@/lib/toast";

type DndProps = ComponentProps<typeof DndContext>;

const PERMS = new Set<string>();
const mockSearchParams = new URLSearchParams();
const mockDnd: { props: DndProps | null } = { props: null };

jest.mock("@dnd-kit/core", () => {
  const actual = jest.requireActual("@dnd-kit/core");
  const React = jest.requireActual("react");
  return {
    ...actual,
    DndContext: (props: DndProps) => {
      mockDnd.props = props;
      return React.createElement(actual.DndContext, props);
    },
  };
});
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
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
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
const changeStatus = api.changeStatus as jest.Mock;
const bulkChangeStatus = api.bulkChangeStatus as jest.Mock;
const bulkDeleteApplications = api.bulkDeleteApplications as jest.Mock;

function application(overrides: Partial<ApplicationListItem>): ApplicationListItem {
  return {
    id: "a1",
    reference: "ADM-2026-0001",
    status: "submitted",
    source: "online",
    child_name: "Ama Mensah",
    date_of_birth: "2019-04-02",
    grade_level: { id: "g1", name: "Grade 1" },
    intake_label: null,
    guardian_name: "Efua Mensah",
    contact_email: "efua@example.com",
    contact_phone: null,
    document_count: 0,
    fee_state: "not_required",
    fee_amount: null,
    created_at: "2026-03-01T09:00:00Z",
    status_changed_at: null,
    ...overrides,
  };
}

const SUBMITTED = application({});
const OFFERED = application({ id: "a2", reference: "ADM-2026-0002", status: "offered", child_name: "Kofi Owusu" });
const DECLINED = application({ id: "a3", reference: "ADM-2026-0003", status: "declined", child_name: "Yaa Asante" });
const ENROLLED = application({ id: "a4", reference: "ADM-2026-0004", status: "enrolled", child_name: "Esi Boateng" });

/** What each column holds; a column not named here is empty. */
let cards: Partial<Record<ApplicationStatus, ApplicationListItem[]>>;

const column = (label: string) => screen.getByRole("region", { name: label });
const card = (name: string) => screen.getByRole("link", { name }).closest("li")!;

const renderBoard = async () => {
  render(<ApplicationListContent />);
  await screen.findByRole("link", { name: "Ama Mensah" });
};

/** Drop `item` on the column of `to`, as the drag library would report it. */
const drop = (item: ApplicationListItem, to: ApplicationStatus | null) =>
  act(() => {
    mockDnd.props!.onDragEnd!({
      active: { id: item.id, data: { current: { application: item } } },
      over: to ? { id: to } : null,
    } as unknown as Parameters<NonNullable<DndProps["onDragEnd"]>>[0]);
  });

beforeEach(() => {
  jest.clearAllMocks();
  mockDnd.props = null;
  window.history.replaceState(null, "", "/");
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  mockSearchParams.set("view", "board");
  PERMS.clear();
  ["read", "create", "update", "delete", "decide", "enrol"].forEach((p) => PERMS.add(p));
  cards = { submitted: [SUBMITTED], offered: [OFFERED], declined: [DECLINED], enrolled: [ENROLLED] };
  fetchApplications.mockImplementation(async (filters: ApplicationFilters) => {
    const items = cards[filters.status as ApplicationStatus] ?? [];
    return { items, total: items.length, page: filters.page ?? 1, size: 20, pages: 1 };
  });
  (api.fetchStatusCounts as jest.Mock).mockResolvedValue([
    { status: "submitted", count: 1 },
    { status: "offered", count: 1 },
    { status: "declined", count: 1 },
    { status: "enrolled", count: 1 },
  ]);
  (api.fetchOptions as jest.Mock).mockResolvedValue({ grade_levels: [], academic_years: [], current_year_id: null });
  changeStatus.mockResolvedValue({});
});

it("shows a column for every status, in order, with its count and its own cards", async () => {
  await renderBoard();
  expect(screen.getAllByRole("region").map((c) => c.getAttribute("aria-label"))).toEqual([
    "Submitted",
    "Under review",
    "Offered",
    "Waiting list",
    "Declined",
    "Withdrawn",
    "Enrolled",
  ]);
  await waitFor(() => expect(within(column("Submitted")).getByTitle("1 application")).toBeInTheDocument());
  expect(within(column("Under review")).getByTitle("0 applications")).toBeInTheDocument();
  expect(within(column("Under review")).getByText("No applications.")).toBeInTheDocument();

  for (const status of api.APPLICATION_STATUSES) {
    expect(fetchApplications).toHaveBeenCalledWith(expect.objectContaining({ status, size: 20, page: 1 }));
  }
  // The status tabs are the list's: a board shows every status at once.
  expect(screen.queryByRole("group", { name: "Status" })).not.toBeInTheDocument();

  const submitted = within(column("Submitted"));
  expect(submitted.getByRole("link", { name: "Ama Mensah" })).toHaveAttribute("href", "/admissions/applications/a1");
  expect(submitted.getByText("ADM-2026-0001")).toBeInTheDocument();
  expect(submitted.getByText("Grade 1")).toBeInTheDocument();
  expect(submitted.getByText("Efua Mensah")).toBeInTheDocument();
  expect(submitted.getByText("Received d:2026-03-01T09:00:00Z")).toBeInTheDocument();
  expect(submitted.getByText("Showing 1 of 1")).toBeInTheDocument();
  expect(submitted.queryByText("submitted")).not.toBeInTheDocument();
  expect(within(column("Offered")).getByRole("link", { name: "Kofi Owusu" })).toBeInTheDocument();
});

it("applies the page's search and filters to every column", async () => {
  mockSearchParams.set("q", "mensah");
  mockSearchParams.set("source", "online");
  await renderBoard();
  for (const status of api.APPLICATION_STATUSES) {
    expect(fetchApplications).toHaveBeenCalledWith(
      expect.objectContaining({ status, q: "mensah", source: "online", size: 20, page: 1 }),
    );
  }
  expect(within(column("Under review")).getByText("No applications match these filters.")).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("Search applications"), { target: { value: "owusu" } });
  await waitFor(() =>
    expect(fetchApplications).toHaveBeenLastCalledWith(expect.objectContaining({ q: "owusu", source: "online" })),
  );
  expect(window.location.search).toContain("q=owusu");
  expect(window.location.search).toContain("view=board");
});

it("loads more cards into a column with Show more, while more remain", async () => {
  const many = Array.from({ length: 25 }, (_, i) =>
    application({ id: `s${i}`, reference: `ADM-${i}`, child_name: i === 0 ? "Ama Mensah" : `Child ${i}` }),
  );
  fetchApplications.mockImplementation(async (filters: ApplicationFilters) => {
    if (filters.status !== "submitted") return { items: [], total: 0, page: 1, size: 20, pages: 1 };
    const page = filters.page ?? 1;
    return { items: many.slice((page - 1) * 20, page * 20), total: 25, page, size: 20, pages: 2 };
  });
  await renderBoard();
  const submitted = within(column("Submitted"));
  expect(submitted.getByText("Showing 20 of 25")).toBeInTheDocument();
  expect(submitted.queryByRole("link", { name: "Child 24" })).not.toBeInTheDocument();
  expect(within(column("Offered")).queryByRole("button", { name: /Show more/ })).not.toBeInTheDocument();

  fireEvent.click(submitted.getByRole("button", { name: "Show more Submitted applications" }));
  expect(await submitted.findByRole("link", { name: "Child 24" })).toBeInTheDocument();
  expect(fetchApplications).toHaveBeenCalledWith(expect.objectContaining({ status: "submitted", size: 20, page: 2 }));
  expect(submitted.getByText("Showing 25 of 25")).toBeInTheDocument();
  expect(submitted.queryByRole("button", { name: /Show more/ })).not.toBeInTheDocument();
});

it("lists only the statuses a card can move to, and makes a plain move straight away", async () => {
  await renderBoard();
  const ama = within(card("Ama Mensah"));
  fireEvent.click(ama.getByRole("button", { name: "Move to… Ama Mensah" }));
  expect(within(ama.getByRole("list")).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "Under review",
    "Offered",
    "Waiting list",
    "Declined",
    "Withdrawn",
  ]);

  fireEvent.click(ama.getByRole("button", { name: "Under review" }));
  await waitFor(() => expect(changeStatus).toHaveBeenCalledWith("a1", "under_review", null));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await waitFor(() => expect(toast).toHaveBeenCalledWith("Status changed"));

  const yaa = within(card("Yaa Asante"));
  fireEvent.click(yaa.getByRole("button", { name: "Move to… Yaa Asante" }));
  expect(within(yaa.getByRole("list")).getAllByRole("button").map((b) => b.textContent)).toEqual(["Under review"]);
  // An enrolled application moves nowhere.
  expect(within(card("Esi Boateng")).queryByRole("button", { name: /Move to/ })).not.toBeInTheDocument();
});

it("asks for the reason a move needs, and sends it", async () => {
  await renderBoard();
  const yaa = within(card("Yaa Asante"));
  fireEvent.click(yaa.getByRole("button", { name: "Move to… Yaa Asante" }));
  fireEvent.click(yaa.getByRole("button", { name: "Under review" }));

  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("Move to Under review")).toBeInTheDocument();
  expect(within(dialog).getByText(/Yaa Asante \(ADM-2026-0003\) moves from Declined to Under review\./)).toBeInTheDocument();
  const reason = within(dialog).getByLabelText(/^Reason/);
  expect(reason).toHaveAttribute("maxLength", "1000");

  // Spaces alone are not a reason.
  fireEvent.change(reason, { target: { value: "   " } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));
  expect(within(dialog).getByText("Reason is required.")).toBeInTheDocument();
  expect(changeStatus).not.toHaveBeenCalled();

  fireEvent.change(reason, { target: { value: " A place opened up. " } });
  expect(within(dialog).queryByText("Reason is required.")).not.toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));
  await waitFor(() => expect(changeStatus).toHaveBeenCalledWith("a3", "under_review", "A place opened up."));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(toast).toHaveBeenCalledWith("Status changed");
});

it("offers a message to the family before a decision, and says they are emailed", async () => {
  await renderBoard();
  const ama = within(card("Ama Mensah"));
  fireEvent.click(ama.getByRole("button", { name: "Move to… Ama Mensah" }));
  fireEvent.click(ama.getByRole("button", { name: "Offered" }));

  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByLabelText("Message to the family (optional)")).toBeInTheDocument();
  expect(within(dialog).getByText(/The family is emailed about this if that notification is switched on/)).toBeInTheDocument();
  expect(changeStatus).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));
  await waitFor(() => expect(changeStatus).toHaveBeenCalledWith("a1", "offered", null));
});

it("requires the message when an offer is taken back", async () => {
  await renderBoard();
  const kofi = within(card("Kofi Owusu"));
  fireEvent.click(kofi.getByRole("button", { name: "Move to… Kofi Owusu" }));
  fireEvent.click(kofi.getByRole("button", { name: "Declined" }));
  const dialog = screen.getByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));
  expect(within(dialog).getByText("Message to the family is required.")).toBeInTheDocument();
  expect(changeStatus).not.toHaveBeenCalled();
});

it("shows the server's refusal inside the dialog and keeps it open", async () => {
  changeStatus.mockRejectedValue(new Error("Someone else has already enrolled this application."));
  await renderBoard();
  const yaa = within(card("Yaa Asante"));
  fireEvent.click(yaa.getByRole("button", { name: "Move to… Yaa Asante" }));
  fireEvent.click(yaa.getByRole("button", { name: "Under review" }));
  const dialog = screen.getByRole("dialog");
  fireEvent.change(within(dialog).getByLabelText(/^Reason/), { target: { value: "Asked to look again." } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));
  expect(await within(dialog).findByText("Someone else has already enrolled this application.")).toBeInTheDocument();
  expect(toast).not.toHaveBeenCalled();

  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("shows the server's message when a plain move fails", async () => {
  changeStatus.mockRejectedValue(new Error("This application was deleted."));
  await renderBoard();
  const ama = within(card("Ama Mensah"));
  fireEvent.click(ama.getByRole("button", { name: "Move to… Ama Mensah" }));
  fireEvent.click(ama.getByRole("button", { name: "Withdrawn" }));
  await waitFor(() => expect(toast).toHaveBeenCalledWith("This application was deleted.", "error"));
});

it("refuses a drop the rules don't allow, and says why", async () => {
  await renderBoard();
  drop(DECLINED, "offered");
  expect(toast).toHaveBeenCalledWith("A declined application can't be moved to Offered. Reopen it first.", "error");

  drop(OFFERED, "enrolled");
  expect(toast).toHaveBeenCalledWith("Open the application and use Enrol.", "error");

  drop(ENROLLED, "withdrawn");
  expect(toast).toHaveBeenCalledWith(
    "This application has become a student, so its status can no longer change.",
    "error",
  );
  expect(changeStatus).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("does nothing for a drop on the card's own column or outside the board", async () => {
  await renderBoard();
  drop(SUBMITTED, "submitted");
  drop(SUBMITTED, null);
  expect(toast).not.toHaveBeenCalled();
  expect(changeStatus).not.toHaveBeenCalled();
});

it("makes an allowed drop, asking for the note first when one is needed", async () => {
  await renderBoard();
  drop(SUBMITTED, "withdrawn");
  await waitFor(() => expect(changeStatus).toHaveBeenCalledWith("a1", "withdrawn", null));

  drop(OFFERED, "waitlisted");
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("Move to Waiting list")).toBeInTheDocument();
  fireEvent.change(within(dialog).getByLabelText(/^Message to the family/), { target: { value: "The class filled." } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));
  await waitFor(() => expect(changeStatus).toHaveBeenCalledWith("a2", "waitlisted", "The class filled."));
});

it("refuses a drop the user has no right to make, and offers them only the moves they have", async () => {
  PERMS.clear();
  ["read", "update"].forEach((p) => PERMS.add(p));
  await renderBoard();
  drop(SUBMITTED, "offered");
  expect(toast).toHaveBeenCalledWith("You don't have permission to decide applications.", "error");
  expect(changeStatus).not.toHaveBeenCalled();

  const ama = within(card("Ama Mensah"));
  fireEvent.click(ama.getByRole("button", { name: "Move to… Ama Mensah" }));
  expect(within(ama.getByRole("list")).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "Under review",
    "Withdrawn",
  ]);
  // Reopening a declined application is a decision.
  expect(within(card("Yaa Asante")).queryByRole("button", { name: /Move to/ })).not.toBeInTheDocument();
});

it("shows someone who may only read no tick boxes and no way to move a card", async () => {
  PERMS.clear();
  PERMS.add("read");
  await renderBoard();
  expect(screen.queryByLabelText("Select Ama Mensah")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Move to/ })).not.toBeInTheDocument();
  drop(SUBMITTED, "under_review");
  expect(toast).toHaveBeenCalledWith("You don't have permission to change applications.", "error");
  expect(changeStatus).not.toHaveBeenCalled();
});

it("uses the same bulk bar for ticked cards: change status and delete", async () => {
  bulkChangeStatus.mockResolvedValue({
    done: 1,
    failed: [{ id: "a3", label: "ADM-2026-0003 Yaa Asante", reason: "A declined application can't be moved to withdrawn." }],
  });
  bulkDeleteApplications.mockResolvedValue({ done: 1, failed: [] });
  await renderBoard();
  expect(screen.queryByRole("button", { name: "Change status" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByLabelText("Select Ama Mensah"));
  fireEvent.click(screen.getByLabelText("Select Yaa Asante"));
  expect(screen.getByText("2 selected")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Change status" }));
  const dialog = screen.getByRole("dialog");
  fireEvent.change(within(dialog).getByLabelText(/New status/), { target: { value: "withdrawn" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Change status" }));
  await waitFor(() => expect(bulkChangeStatus).toHaveBeenCalledWith(["a1", "a3"], "withdrawn", null));
  expect(await screen.findByText("1 changed. 1 could not be changed:")).toBeInTheDocument();
  expect(screen.getByText("ADM-2026-0003 Yaa Asante")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(screen.getByLabelText("Select Ama Mensah")).not.toBeChecked();

  fireEvent.click(screen.getByLabelText("Select Kofi Owusu"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
  expect(screen.getByText("Delete 1 application?")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
  await waitFor(() => expect(bulkDeleteApplications).toHaveBeenCalledWith(["a2"]));
  await waitFor(() => expect(toast).toHaveBeenCalledWith("1 application deleted"));
});

it("switches between the list and the board, keeping the choice in the URL", async () => {
  await renderBoard();
  const view = within(screen.getByRole("group", { name: "View" }));
  expect(view.getByRole("button", { name: "Board" })).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(view.getByRole("button", { name: "List" }));
  expect(await screen.findByRole("table")).toBeInTheDocument();
  expect(window.location.search).not.toContain("view=");
  expect(screen.getByRole("group", { name: "Status" })).toBeInTheDocument();

  fireEvent.click(view.getByRole("button", { name: "Board" }));
  expect(await screen.findByRole("region", { name: "Submitted" })).toBeInTheDocument();
  expect(window.location.search).toContain("view=board");
});

describe("the map of allowed moves", () => {
  const all = () => true;

  it("has every status, and nothing moves to Submitted or out of Enrolled", () => {
    expect(Object.keys(TRANSITIONS).sort()).toEqual([...api.APPLICATION_STATUSES].sort());
    expect(TRANSITIONS.enrolled).toEqual({});
    for (const from of api.APPLICATION_STATUSES) {
      expect(TRANSITIONS[from].submitted).toBeUndefined();
      expect(TRANSITIONS[from].enrolled).toBeUndefined();
    }
  });

  it("names the moves from each status", () => {
    expect(allowedMoves("waitlisted", all)).toEqual(["offered", "declined", "withdrawn"]);
    expect(allowedMoves("offered", all)).toEqual(["waitlisted", "declined", "withdrawn"]);
    expect(allowedMoves("withdrawn", all)).toEqual(["under_review"]);
    expect(allowedMoves("enrolled", all)).toEqual([]);
    expect(allowedMoves("submitted", (verb) => verb === "decide")).toEqual(["offered", "waitlisted", "declined"]);
  });

  it("says why a move is refused, by label", () => {
    expect(moveProblem("submitted", "offered", all)).toBeNull();
    expect(moveProblem("withdrawn", "declined", all)).toBe(
      "A withdrawn application can't be moved to Declined. Reopen it first.",
    );
    expect(moveProblem("offered", "under_review", all)).toBe("An offered application can't be moved to Under review.");
    expect(moveProblem("under_review", "submitted", all)).toBe("An application can't be moved back to Submitted.");
    expect(moveProblem("offered", "enrolled", all)).toBe("Open the application and use Enrol.");
  });
});
