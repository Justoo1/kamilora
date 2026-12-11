/**
 * The board, against a mocked data layer.
 *
 * `lib/study-radar` is mocked rather than `fetch`, so these tests exercise the
 * component's behaviour and not the HTTP client, which has its own tests.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { KanbanBoard } from "@/components/study-radar/KanbanBoard";
import * as api from "@/lib/study-radar";
import { STATE_ORDER, type StudyStatus } from "@/lib/study-radar";
import { makeStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchStudies: jest.fn(),
  fetchTransitions: jest.fn(),
  fetchStatuses: jest.fn(),
  changeStudyState: jest.fn(),
}));

const replace = jest.fn();
// useUrlFilters writes filters to the URL with history.replaceState — no
// navigation — so that is where a filter change shows up.
const replaceState = jest.spyOn(window.history, "replaceState");
jest.mock("next/navigation", () => ({
  usePathname: () => "/study-radar/studies",
  useRouter: () => ({ replace }),
  useSearchParams: () => new URLSearchParams(),
}));

const fetchStudies = api.fetchStudies as jest.Mock;
const fetchTransitions = api.fetchTransitions as jest.Mock;
const fetchStatuses = api.fetchStatuses as jest.Mock;

/** One active status per non-terminal lifecycle state, in board order — the
 *  status ladder that decides which columns the board shows (excludes
 *  "completed"/"cancelled", matching the model's "Terminated has none"). */
function fullLadder(): StudyStatus[] {
  return STATE_ORDER.filter((s) => s !== "completed" && s !== "cancelled").map(
    (state, i) => ({
      id: `status-${state}`,
      code: state,
      name: state,
      sequence: (i + 1) * 10,
      percentage: 0,
      operation: "operational",
      state_association: state,
      next_status_id: null,
      previous_status_id: null,
      valid_for_reporting: true,
      is_active: true,
    }),
  );
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  fetchStudies.mockResolvedValue([
    makeStudy({ id: "a", title: "Rat tox study", state: "uninitiated" }),
    makeStudy({ id: "b", title: "Dog PK study", state: "experimental" }),
  ]);
  fetchTransitions.mockResolvedValue([]);
  fetchStatuses.mockResolvedValue(fullLadder());
});

describe("KanbanBoard", () => {
  it("renders the studies it loaded", async () => {
    render(<KanbanBoard />);
    expect(await screen.findByText("Rat tox study")).toBeInTheDocument();
    expect(screen.getByText("Dog PK study")).toBeInTheDocument();
  });

  it("shows a column per lifecycle stage", async () => {
    render(<KanbanBoard />);
    await screen.findByText("Rat tox study");
    for (const label of ["New", "Negotiation", "Won", "Uninitiated", "Experimental"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
  });

  it("hides the terminal columns until something is in them", async () => {
    // Two dead columns of width is a real cost on a board this wide.
    render(<KanbanBoard />);
    await screen.findByText("Rat tox study");
    expect(screen.queryByText("Cancelled")).not.toBeInTheDocument();

    fetchStudies.mockResolvedValue([makeStudy({ id: "c", state: "cancelled" })]);
  });

  it("shows the terminal column once a study reaches it", async () => {
    fetchStudies.mockResolvedValue([
      makeStudy({ id: "c", title: "Withdrawn", state: "cancelled" }),
    ]);
    render(<KanbanBoard />);
    expect(await screen.findByText("Withdrawn")).toBeInTheDocument();
    expect(screen.getByText("Cancelled")).toBeInTheDocument();
  });

  it("writes the search term to the URL so a filtered view can be shared", async () => {
    render(<KanbanBoard />);
    await screen.findByText("Rat tox study");

    fireEvent.change(screen.getByPlaceholderText(/search/i), {
      target: { value: "tox" },
    });

    await waitFor(() => expect(replaceState).toHaveBeenCalled());
    expect(replaceState.mock.calls.at(-1)?.[2]).toContain("q=tox");
  });

  it("reports a load failure instead of showing an empty board", async () => {
    fetchStudies.mockRejectedValue(new Error("Backend unavailable"));
    render(<KanbanBoard />);
    expect(await screen.findByText(/backend unavailable/i)).toBeInTheDocument();
  });

  it("counts the studies on screen", async () => {
    render(<KanbanBoard />);
    expect(await screen.findByText(/2 studies/)).toBeInTheDocument();
  });

  it("offers a link to create a study", async () => {
    render(<KanbanBoard />);
    expect(await screen.findByRole("link", { name: /create/i })).toHaveAttribute(
      "href",
      "/study-radar/studies/new",
    );
  });

  it("orders columns by the status ladder's sequence, not the lifecycle's own order", async () => {
    // Sequence the ladder backwards relative to STATE_ORDER — "Won" first.
    fetchStatuses.mockResolvedValue([
      {
        id: "s-won",
        code: "won",
        name: "Won",
        sequence: 10,
        percentage: 0,
        operation: "operational",
        state_association: "won",
        next_status_id: null,
        previous_status_id: null,
        valid_for_reporting: true,
        is_active: true,
      },
      {
        id: "s-new",
        code: "new",
        name: "New",
        sequence: 20,
        percentage: 0,
        operation: "operational",
        state_association: "new",
        next_status_id: null,
        previous_status_id: null,
        valid_for_reporting: true,
        is_active: true,
      },
    ] satisfies StudyStatus[]);
    render(<KanbanBoard />);
    await screen.findByText("Rat tox study");

    const headings = screen
      .getAllByText(/^(Won|New)$/)
      .map((el) => el.textContent);
    expect(headings).toEqual(["Won", "New"]);
  });

  it("takes a column off the board once its status is deleted, even though the lifecycle state still exists", async () => {
    // A ladder with no status pointing at "negotiation" — a deleted status.
    fetchStatuses.mockResolvedValue(
      fullLadder().filter((s) => s.state_association !== "negotiation"),
    );
    render(<KanbanBoard />);
    await screen.findByText("Rat tox study");
    expect(screen.queryByText("Negotiation")).not.toBeInTheDocument();
  });

  it("keeps a column visible if it still holds studies, even without a status pointing at it", async () => {
    fetchStatuses.mockResolvedValue(
      fullLadder().filter((s) => s.state_association !== "uninitiated"),
    );
    render(<KanbanBoard />);
    expect(await screen.findByText("Rat tox study")).toBeInTheDocument();
    expect(screen.getByText("Uninitiated")).toBeInTheDocument();
  });

  it("folds and unfolds a column", async () => {
    render(<KanbanBoard />);
    await screen.findByText("Rat tox study");

    fireEvent.click(screen.getByTitle("Collapse New"));
    expect(screen.queryByTitle("Collapse New")).not.toBeInTheDocument();
    expect(screen.getByTitle("Expand New")).toBeInTheDocument();

    fireEvent.click(screen.getByTitle("Expand New"));
    expect(await screen.findByTitle("Collapse New")).toBeInTheDocument();
  });
});
