/**
 * The scheduled-activities card inside Chatter (CRM rebuild, stage B; QA
 * round 2 made it appear only with something on it).
 *
 * What a user leans on: the open activities on the record with their state,
 * scheduling one with the type, due day and assignee it was given, finishing
 * one with feedback, and Chatter being told to reload its thread afterwards
 * (the done note lands there). Whether the card shows at all is Chatter's
 * call and is tested with it.
 */

import { useState } from "react";
import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ActivitiesPanel } from "@/components/shared/Chatter/ActivitiesPanel";
import * as activities from "@/lib/activities";
import * as directory from "@/lib/user-directory";
import type { Activity } from "@/lib/activities";

jest.mock("@/lib/activities", () => ({
  ...jest.requireActual("@/lib/activities"),
  fetchActivityTypes: jest.fn(),
  fetchRecordActivities: jest.fn(),
  createActivity: jest.fn(),
  markActivityDone: jest.fn(),
  cancelActivity: jest.fn(),
}));

jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: jest.fn(),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u-1", email: "riley@test.com", full_name: "Riley Rep", groups: [] },
      accessToken: "token",
    },
  }),
}));

const TYPES = [
  { id: "t-call", name: "Call", icon: "phone", sequence: 0, is_active: true },
  { id: "t-mail", name: "Email", icon: "mail", sequence: 1, is_active: true },
];

function activity(overrides: Partial<Activity> = {}): Activity {
  return {
    id: "a-1",
    res_model: "crm_opportunities",
    res_id: "opp-1",
    res_title: "Dog PK crossover",
    activity_type: TYPES[0],
    summary: "Call back about the offer",
    note: null,
    due_on: "2026-10-10",
    state: "overdue",
    status: "planned",
    assignee: { id: "u-1", full_name: "Riley Rep", email: "riley@test.com" },
    ...overrides,
  };
}

/** The card as Chatter mounts it: Chatter owns whether the form is open. */
function Card({
  activities,
  onChanged = jest.fn(),
  resModel = "crm_opportunities",
  resId = "opp-1",
}: {
  activities: Activity[];
  onChanged?: () => void;
  resModel?: string;
  resId?: string;
}) {
  const [scheduling, setScheduling] = useState(false);
  return (
    <ActivitiesPanel
      resModel={resModel}
      resId={resId}
      activities={activities}
      error={null}
      scheduling={scheduling}
      onSchedulingChange={setScheduling}
      onChanged={onChanged}
    />
  );
}

const fetchActivityTypes = activities.fetchActivityTypes as jest.Mock;
const createActivity = activities.createActivity as jest.Mock;
const markActivityDone = activities.markActivityDone as jest.Mock;
const listUserDirectory = directory.listUserDirectory as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  fetchActivityTypes.mockResolvedValue(TYPES);
  // Riley (the signed-in user) is deliberately not first, so a picker that
  // fell back to the first entry would not pass the default assertion by luck.
  listUserDirectory.mockResolvedValue([
    { id: "u-2", email: "morgan@test.com", full_name: "Morgan Manager", active: true },
    { id: "u-1", email: "riley@test.com", full_name: "Riley Rep", active: true },
  ]);
});

describe("ActivitiesPanel", () => {
  it("lists the open activities with their state and assignee", async () => {
    render(
      <Card
        activities={[
          activity(),
          activity({ id: "a-2", summary: "Send the brochure", activity_type: TYPES[1], due_on: "2026-11-01", state: "planned" }),
        ]}
      />,
    );

    const first = await screen.findByTestId("activity-a-1");
    expect(first).toHaveTextContent("Call — Call back about the offer");
    expect(first).toHaveTextContent("Overdue");
    expect(first).toHaveTextContent("Riley Rep");
    expect(screen.getByTestId("activity-a-2")).toHaveTextContent("Planned");
    expect(screen.getByRole("region", { name: "Activities" })).toHaveTextContent("Activities2");
  });

  it("schedules an activity with the type, due day and assignee given", async () => {
    createActivity.mockResolvedValue(activity({ id: "a-9" }));
    const onChanged = jest.fn();
    render(<Card activities={[]} resModel="sale_orders" resId="so-1" onChanged={onChanged} />);

    fireEvent.click(screen.getByRole("button", { name: /schedule activity/i }));
    const form = await screen.findByTestId("schedule-activity-form");
    await within(form).findByRole("option", { name: "Email" });
    fireEvent.change(within(form).getByLabelText("Type"), { target: { value: "t-mail" } });
    fireEvent.change(within(form).getByLabelText("Summary"), { target: { value: "Send the proposal" } });
    fireEvent.change(within(form).getByLabelText("Due"), { target: { value: "2026-10-20" } });
    // Assigned to is a searchable dropdown: open it and pick from the list.
    fireEvent.click(within(form).getByLabelText("Assigned to"));
    fireEvent.mouseDown(await within(form).findByText("Morgan Manager"));
    expect(within(form).getByLabelText("Assigned to")).toHaveTextContent("Morgan Manager");
    fireEvent.click(within(form).getByRole("button", { name: "Schedule" }));

    await waitFor(() =>
      expect(createActivity).toHaveBeenCalledWith("sale_orders", "so-1", {
        activity_type_id: "t-mail",
        summary: "Send the proposal",
        note: null,
        due_on: "2026-10-20",
        assignee_id: "u-2",
      }),
    );
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByTestId("schedule-activity-form")).not.toBeInTheDocument());
  });

  it("assigns to the signed-in user by name unless told otherwise", async () => {
    createActivity.mockResolvedValue(activity({ id: "a-9" }));
    render(<Card activities={[]} />);
    fireEvent.click(screen.getByRole("button", { name: /schedule activity/i }));
    const form = await screen.findByTestId("schedule-activity-form");

    const assignee = within(form).getByLabelText("Assigned to");
    expect(assignee).toHaveTextContent("Riley Rep");
    fireEvent.click(assignee);
    expect(await within(form).findByText("Morgan Manager")).toBeInTheDocument();
    expect(within(form).queryByText("Me")).not.toBeInTheDocument();
    fireEvent.keyDown(within(form).getByPlaceholderText("Search people…"), { key: "Escape" });

    fireEvent.change(within(form).getByLabelText("Summary"), { target: { value: "Ring back" } });
    fireEvent.click(within(form).getByRole("button", { name: "Schedule" }));
    await waitFor(() =>
      expect(createActivity).toHaveBeenCalledWith("crm_opportunities", "opp-1", expect.objectContaining({ assignee_id: "u-1" })),
    );
  });

  it("marks an activity done with feedback and tells Chatter to reload", async () => {
    markActivityDone.mockResolvedValue(activity({ state: "done", status: "done" }));
    const onChanged = jest.fn();
    render(<Card activities={[activity()]} onChanged={onChanged} />);
    const row = await screen.findByTestId("activity-a-1");

    fireEvent.click(within(row).getByRole("button", { name: "Done" }));
    fireEvent.change(within(row).getByLabelText("Feedback"), { target: { value: "They want the GLP first." } });
    fireEvent.click(within(row).getByRole("button", { name: "Mark done" }));

    await waitFor(() => expect(markActivityDone).toHaveBeenCalledWith("a-1", "They want the GLP first."));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });
});
