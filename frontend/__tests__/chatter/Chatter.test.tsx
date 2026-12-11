/**
 * The shared Chatter thread (CRM QA rounds 1 and 2).
 *
 * What a reader leans on: a page that says so starts with the composer and
 * timeline folded behind a header that still says how much history there is,
 * the timeline shows the latest page and "Show older" pages back from the
 * oldest message shown; every other page starts open, as before. Where the
 * page opts in to activities, a record with nothing scheduled shows one
 * "Schedule activity" button in the header and no card, and the Activities
 * card appears only while there is a next step on it (or one being written).
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import * as chatter from "@/lib/chatter";
import * as activities from "@/lib/activities";
import type { ChatterMessage } from "@/lib/chatter";
import type { Activity } from "@/lib/activities";

jest.mock("@/lib/chatter", () => ({
  ...jest.requireActual("@/lib/chatter"),
  getThread: jest.fn(),
  getThreadCount: jest.fn(),
  getFollowers: jest.fn(),
  postMessage: jest.fn(),
  deleteMessage: jest.fn(),
  addFollower: jest.fn(),
  removeFollower: jest.fn(),
}));
jest.mock("@/lib/activities", () => ({
  ...jest.requireActual("@/lib/activities"),
  fetchActivityTypes: jest.fn(),
  fetchRecordActivities: jest.fn(),
  createActivity: jest.fn(),
  markActivityDone: jest.fn(),
  cancelActivity: jest.fn(),
}));
jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: jest.fn().mockResolvedValue([]),
}));
jest.mock("@/lib/use-synapse-events", () => ({ SYNAPSE_CHATTER_EVENT: "synapse:chatter" }));
jest.mock("@/components/shared/Chatter/Composer", () => ({ Composer: () => <div data-testid="composer" /> }));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u-1", email: "riley@test.com", full_name: "Riley Rep", is_admin: false, groups: [] },
      accessToken: "token",
    },
  }),
}));

function msg(i: number): ChatterMessage {
  return {
    id: `m-${i}`,
    res_model: "crm_opportunities",
    res_id: "opp-1",
    author: { id: "u-1", full_name: "Riley Rep", email: "riley@test.com", picture: null },
    message_type: "comment",
    body: `Note ${i}`,
    is_internal: false,
    tracking_values: [],
    created_at: `2026-10-${String(i).padStart(2, "0")}T10:00:00Z`,
  };
}
const range = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, k) => msg(from + k));

const CALL = { id: "t-call", name: "Call", icon: "phone", sequence: 0, is_active: true };

function activity(): Activity {
  return {
    id: "a-1",
    res_model: "crm_opportunities",
    res_id: "opp-1",
    res_title: "Dog PK crossover",
    activity_type: CALL,
    summary: "Call back about the offer",
    note: null,
    due_on: "2026-10-10",
    state: "overdue",
    status: "planned",
    assignee: { id: "u-1", full_name: "Riley Rep", email: "riley@test.com" },
  };
}

const getThread = chatter.getThread as jest.Mock;
const getThreadCount = chatter.getThreadCount as jest.Mock;
const getFollowers = chatter.getFollowers as jest.Mock;
const fetchRecordActivities = activities.fetchRecordActivities as jest.Mock;
const fetchActivityTypes = activities.fetchActivityTypes as jest.Mock;
const createActivity = activities.createActivity as jest.Mock;
const markActivityDone = activities.markActivityDone as jest.Mock;

const scheduleButtons = () => screen.queryAllByRole("button", { name: "Schedule activity" });
const card = () => screen.queryByRole("region", { name: "Activities" });

beforeEach(() => {
  jest.clearAllMocks();
  getFollowers.mockResolvedValue([]);
  getThreadCount.mockResolvedValue({ total: 12 });
  // Oldest first, as the server sends it: the latest page is notes 3–12, and
  // paging back from note 3 brings notes 1–2.
  getThread.mockImplementation((_m: string, _r: string, params?: { before?: string }) =>
    Promise.resolve(params?.before ? range(1, 2) : range(3, 12)),
  );
  fetchRecordActivities.mockResolvedValue([]);
  fetchActivityTypes.mockResolvedValue([CALL]);
});

describe("Chatter", () => {
  it("starts folded where the page says so and pages back on demand", async () => {
    // Its own record: an opened thread stays open for the rest of the visit.
    render(<Chatter resModel="crm_opportunities" resId="opp-9" activities startFolded />);

    const toggle = await screen.findByRole("button", { name: "Audit Trail · 12" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByTestId("composer")).not.toBeInTheDocument();
    expect(screen.queryByText("Note 12")).not.toBeInTheDocument();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("composer")).toBeInTheDocument();
    expect(await screen.findByText("Note 12")).toBeInTheDocument();
    expect(screen.getByText("Note 3")).toBeInTheDocument();
    expect(screen.queryByText("Note 2")).not.toBeInTheDocument();
    expect(getThread).toHaveBeenCalledWith("crm_opportunities", "opp-9", { limit: 10 });

    fireEvent.click(screen.getByRole("button", { name: "Show older (2 more)" }));
    expect(await screen.findByText("Note 1")).toBeInTheDocument();
    expect(getThread).toHaveBeenLastCalledWith("crm_opportunities", "opp-9", {
      limit: 10,
      before: "2026-10-03T10:00:00Z",
    });
    expect(screen.queryByRole("button", { name: /show older/i })).not.toBeInTheDocument();
  });

  it("with nothing scheduled, activities are one header button that opens the form in a card", async () => {
    createActivity.mockResolvedValue(activity());
    render(<Chatter resModel="crm_opportunities" resId="opp-1" activities startFolded />);

    const button = await screen.findByRole("button", { name: "Schedule activity" });
    expect(card()).not.toBeInTheDocument();
    expect(screen.queryByText("No next step scheduled.")).not.toBeInTheDocument();

    // Cancelling the form takes the card away again.
    fireEvent.click(button);
    let region = await screen.findByRole("region", { name: "Activities" });
    expect(within(region).getByTestId("schedule-activity-form")).toBeInTheDocument();
    expect(scheduleButtons()).toHaveLength(0);
    fireEvent.click(within(region).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(card()).not.toBeInTheDocument());
    expect(scheduleButtons()).toHaveLength(1);

    // Scheduling one keeps the card, now listing it, and the header button is
    // the card's.
    fireEvent.click(screen.getByRole("button", { name: "Schedule activity" }));
    region = await screen.findByRole("region", { name: "Activities" });
    await within(region).findByRole("option", { name: "Call" });
    fetchRecordActivities.mockResolvedValue([activity()]);
    fireEvent.click(within(region).getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(createActivity).toHaveBeenCalled());
    expect(await within(region).findByTestId("activity-a-1")).toHaveTextContent("Call back about the offer");
    expect(screen.queryByTestId("schedule-activity-form")).not.toBeInTheDocument();
    expect(scheduleButtons()).toHaveLength(1);
    expect(within(region).getByRole("button", { name: "Schedule activity" })).toBeInTheDocument();
  });

  it("with a next step, the card stays in view while folded, and finishing the last one folds it back to the button", async () => {
    fetchRecordActivities.mockResolvedValue([activity()]);
    markActivityDone.mockResolvedValue({ ...activity(), state: "done", status: "done" });
    render(<Chatter resModel="crm_opportunities" resId="opp-1" activities startFolded />);

    const region = await screen.findByRole("region", { name: "Activities" });
    expect(within(region).getByTestId("activity-a-1")).toHaveTextContent("Overdue");
    expect(screen.getByRole("button", { name: "Audit Trail · 12" })).toHaveAttribute("aria-expanded", "false");
    expect(scheduleButtons()).toHaveLength(1);
    expect(within(region).getByRole("button", { name: "Schedule activity" })).toBeInTheDocument();

    fetchRecordActivities.mockResolvedValue([]);
    const row = within(region).getByTestId("activity-a-1");
    fireEvent.click(within(row).getByRole("button", { name: "Done" }));
    fireEvent.click(within(row).getByRole("button", { name: "Mark done" }));
    await waitFor(() => expect(markActivityDone).toHaveBeenCalledWith("a-1", null));
    await waitFor(() => expect(card()).not.toBeInTheDocument());
    expect(scheduleButtons()).toHaveLength(1);
    // The done note lands on the thread, so the thread was reloaded.
    expect(getThread.mock.calls.length).toBeGreaterThanOrEqual(2);
  });

  it("starts folded on every page, and opens only when its header is pressed", async () => {
    /* Nii, 2026-10-21: the Audit Trail "should always be closed unless user
       has specifically clicked to show". The count still shows while folded. */
    render(<Chatter resModel="employees" resId="e-1" />);

    const toggle = await screen.findByRole("button", { name: "Audit Trail · 12" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByTestId("composer")).not.toBeInTheDocument();
    expect(screen.queryByText("Note 12")).not.toBeInTheDocument();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("composer")).toBeInTheDocument();
    expect(await screen.findByText("Note 12")).toBeInTheDocument();
    expect(scheduleButtons()).toHaveLength(0);
    expect(card()).not.toBeInTheDocument();
    expect(fetchRecordActivities).not.toHaveBeenCalled();
  });

  it("stays open when the page remounts it, and stays shut once shut", async () => {
    /* A supply request remounts its thread after Approve to reload it; that
       folded a thread the reader had just opened. */
    const { unmount } = render(<Chatter resModel="so.item_request" resId="r-1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Audit Trail · 12" }));
    unmount();

    const again = render(<Chatter resModel="so.item_request" resId="r-1" />);
    const toggle = await screen.findByRole("button", { name: "Audit Trail · 12" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByText("Note 12")).toBeInTheDocument();
    // Another record still starts folded.
    again.unmount();
    render(<Chatter resModel="so.item_request" resId="r-2" />);
    expect(await screen.findByRole("button", { name: "Audit Trail · 12" })).toHaveAttribute("aria-expanded", "false");
  });

  it("forgets the opening once the reader folds it again", async () => {
    const { unmount } = render(<Chatter resModel="so.item_request" resId="r-3" />);
    const toggle = await screen.findByRole("button", { name: "Audit Trail · 12" });
    fireEvent.click(toggle);
    fireEvent.click(toggle);
    unmount();
    render(<Chatter resModel="so.item_request" resId="r-3" />);
    expect(await screen.findByRole("button", { name: "Audit Trail · 12" })).toHaveAttribute("aria-expanded", "false");
  });
});
