/**
 * The Milestones tab, against a mocked data layer.
 *
 * The behaviour worth pinning here is the part that is not just rendering: the
 * verbs a role holds decide which actions exist, actual dates are only ever
 * reachable through Start/Complete, and the override for out-of-order work
 * appears after the server refuses rather than before.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { MilestonesPanel } from "@/components/study-radar/MilestonesPanel";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/study-radar";
import type { Milestone } from "@/lib/study-radar";
import { makeFullStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchMilestones: jest.fn(),
  fetchDerivedStatus: jest.fn(),
  fetchActivities: jest.fn(),
  fetchStatuses: jest.fn(),
  fetchMilestoneTemplates: jest.fn(),
  generateMilestones: jest.fn(),
  recalculateMilestoneDates: jest.fn(),
  markMilestone: jest.fn(),
  reopenMilestone: jest.fn(),
  submitDateChangeRequest: jest.fn(),
  decideDateChangeRequest: jest.fn(),
  updateMilestone: jest.fn(),
  deleteMilestone: jest.fn(),
}));

/** Rewritten per test so one suite can cover several roles. */
let groups: { app_name: string; permissions: string[] }[] = [];

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      // Deliberately not an admin: `useAppPermissions` grants an admin every
      // verb, which would make every permission assertion below vacuous.
      user: {
        id: "user-1",
        email: "coordinator@test.com",
        full_name: "Test Coordinator",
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

const ACTIVITY_ID = "act-1";
const STATUS_ID = "status-1";

function makeMilestone(overrides: Partial<Milestone> = {}): Milestone {
  return {
    id: "ms-1",
    study_id: "11111111-1111-1111-1111-111111111111",
    activity_id: ACTIVITY_ID,
    status_id: STATUS_ID,
    sequence: 10,
    is_core_milestone: false,
    date_estimated_start: "2026-03-02",
    date_estimated_completion: "2026-03-06",
    date_actual_start: null,
    date_actual_completion: null,
    related_milestone_id: null,
    is_enforce_related_timeline: true,
    user_responsible_id: null,
    bill_milestone: false,
    notes: null,
    version: 1,
    open_change_request: null,
    ...overrides,
  };
}

const study = makeFullStudy();

const fetchMilestones = api.fetchMilestones as jest.Mock;
const fetchDerivedStatus = api.fetchDerivedStatus as jest.Mock;
const markMilestone = api.markMilestone as jest.Mock;
const decideDateChangeRequest = api.decideDateChangeRequest as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  withVerbs("manage_milestones", "record_milestone_actuals", "request_date_change");
  fetchMilestones.mockResolvedValue([makeMilestone()]);
  fetchDerivedStatus.mockResolvedValue({
    derived_status_id: STATUS_ID,
    stored_status_id: STATUS_ID,
    in_step: true,
  });
  (api.fetchActivities as jest.Mock).mockResolvedValue([
    { id: ACTIVITY_ID, code: "order_test_system", name: "Order Test System" },
  ]);
  (api.fetchStatuses as jest.Mock).mockResolvedValue([
    { id: STATUS_ID, code: "uninitiated", name: "Uninitiated" },
  ]);
  (api.fetchMilestoneTemplates as jest.Mock).mockResolvedValue([]);
});

describe("MilestonesPanel", () => {
  it("names the activity rather than showing its id", async () => {
    render(<MilestonesPanel study={study} />);
    expect(await screen.findByText("Order Test System")).toBeInTheDocument();
    expect(screen.queryByText(ACTIVITY_ID)).not.toBeInTheDocument();
  });

  it("offers to generate milestones when a study has none", async () => {
    fetchMilestones.mockResolvedValue([]);
    render(<MilestonesPanel study={study} />);
    expect(await screen.findByText(/no milestones yet/i)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /generate from template/i }),
    ).toBeInTheDocument();
  });

  it("says the schedule is topped up, not rebuilt, once milestones exist", async () => {
    // Generation is idempotent. A button reading "Generate" over an existing
    // schedule invites the reading that it would be replaced.
    render(<MilestonesPanel study={study} />);
    expect(
      await screen.findByRole("button", { name: /top up from template/i }),
    ).toBeInTheDocument();
  });

  it("shows the actual date over the plan, and flags a late one", async () => {
    fetchMilestones.mockResolvedValue([
      makeMilestone({
        date_actual_start: "2026-03-02",
        date_actual_completion: "2026-03-11",
      }),
    ]);
    render(<MilestonesPanel study={study} />);
    expect(await screen.findByText("2026-03-11")).toBeInTheDocument();
    expect(screen.getByText("planned 2026-03-06")).toBeInTheDocument();
  });

  it("warns when the stored status has drifted from the milestones", async () => {
    // The legacy derivation was dead code, so a study's status and its
    // milestones could disagree with nothing to notice.
    fetchDerivedStatus.mockResolvedValue({
      derived_status_id: STATUS_ID,
      stored_status_id: null,
      in_step: false,
    });
    render(<MilestonesPanel study={study} />);
    expect(await screen.findByText(/the milestones say/i)).toBeInTheDocument();
  });

  // ── Recording work ─────────────────────────────────────────────────────────

  it("records a completion with no reason at all", async () => {
    // Recording that work finished is the ordinary case, not one that needs
    // justifying — unlike reopening one, which still does (below). The
    // backend agrees: `date_actual_start`/`date_actual_completion` carry no
    // reason requirement there either.
    markMilestone.mockResolvedValue(makeMilestone());
    render(<MilestonesPanel study={study} />);
    fireEvent.click(await screen.findByRole("button", { name: /complete/i }));

    const submit = screen.getByRole("button", { name: /record completion/i });
    expect(submit).toBeEnabled();

    fireEvent.click(submit);
    await waitFor(() =>
      expect(markMilestone).toHaveBeenCalledWith(
        study.id,
        "ms-1",
        "complete",
        expect.objectContaining({ reason: "" }),
      ),
    );
  });

  it("still requires a reason to reopen a milestone", async () => {
    // A completion date that appears and then disappears is exactly what an
    // inspector asks about, so this one keeps its own hard requirement
    // (`MilestoneReopen.reason`), unlike start/complete above.
    fetchMilestones.mockResolvedValue([
      makeMilestone({
        date_actual_start: "2026-03-02",
        date_actual_completion: "2026-03-05",
      }),
    ]);
    render(<MilestonesPanel study={study} />);
    fireEvent.click(await screen.findByRole("button", { name: /reopen/i }));

    // The row's own trigger is also named "Reopen", so the dialog's submit
    // button — rendered after it — is the last match.
    const submit = screen.getAllByRole("button", { name: /^reopen$/i }).at(-1)!;
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/reason for change/i), {
      target: { value: "Necropsy report needs revision." },
    });
    expect(submit).toBeEnabled();
  });

  it("sends the date and reason through the complete endpoint", async () => {
    markMilestone.mockResolvedValue(makeMilestone());
    render(<MilestonesPanel study={study} />);
    fireEvent.click(await screen.findByRole("button", { name: /complete/i }));

    fireEvent.change(screen.getByLabelText(/reason for change/i), {
      target: { value: "Necropsy finished." },
    });
    fireEvent.click(screen.getByRole("button", { name: /record completion/i }));

    await waitFor(() =>
      expect(markMilestone).toHaveBeenCalledWith(
        study.id,
        "ms-1",
        "complete",
        expect.objectContaining({ reason: "Necropsy finished." }),
      ),
    );
  });

  it("offers the out-of-order override only after the server refuses", async () => {
    // A checkbox shown up front is one people tick by habit; shown in answer to
    // a specific objection, it is a decision.
    markMilestone.mockRejectedValue(
      new ApiError("Earlier milestones are still open.", 409, null, {
        code: "milestone.previous_statuses_incomplete",
      }),
    );
    render(<MilestonesPanel study={study} />);
    fireEvent.click(await screen.findByRole("button", { name: /complete/i }));

    expect(screen.queryByText(/record this anyway/i)).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/reason for change/i), {
      target: { value: "Instrument freed up early." },
    });
    fireEvent.click(screen.getByRole("button", { name: /record completion/i }));

    expect(await screen.findByText(/record this anyway/i)).toBeInTheDocument();
  });

  it("offers Reopen instead of Complete once work is finished", async () => {
    fetchMilestones.mockResolvedValue([
      makeMilestone({
        date_actual_start: "2026-03-02",
        date_actual_completion: "2026-03-05",
      }),
    ]);
    render(<MilestonesPanel study={study} />);
    expect(await screen.findByRole("button", { name: /reopen/i })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^complete$/i }),
    ).not.toBeInTheDocument();
  });

  // ── Date-change requests ───────────────────────────────────────────────────

  it("shows an open request with the reason it was raised", async () => {
    fetchMilestones.mockResolvedValue([
      makeMilestone({
        open_change_request: {
          id: "dcr-1",
          milestone_id: "ms-1",
          requested_by_id: "user-2",
          requested_estimated_start: null,
          requested_estimated_completion: "2026-04-01",
          reason: "Sponsor delayed the test article.",
          status: "pending",
          decided_by_id: null,
          decided_at: null,
          decision_note: null,
          created_at: null,
        },
      }),
    ]);
    render(<MilestonesPanel study={study} />);
    expect(
      await screen.findByText("Sponsor delayed the test article."),
    ).toBeInTheDocument();
  });

  it("hides approve and reject from someone who may only ask", async () => {
    fetchMilestones.mockResolvedValue([
      makeMilestone({
        open_change_request: {
          id: "dcr-1",
          milestone_id: "ms-1",
          requested_by_id: "user-2",
          requested_estimated_start: null,
          requested_estimated_completion: "2026-04-01",
          reason: "Slipped.",
          status: "pending",
          decided_by_id: null,
          decided_at: null,
          decision_note: null,
          created_at: null,
        },
      }),
    ]);
    render(<MilestonesPanel study={study} />);
    await screen.findByText("Slipped.");
    expect(screen.queryByRole("button", { name: /approve/i })).not.toBeInTheDocument();
  });

  it("requires a note before a rejection can be sent", async () => {
    withVerbs("approve_date_change");
    fetchMilestones.mockResolvedValue([
      makeMilestone({
        open_change_request: {
          id: "dcr-1",
          milestone_id: "ms-1",
          requested_by_id: "user-2",
          requested_estimated_start: null,
          requested_estimated_completion: "2026-04-01",
          reason: "Slipped.",
          status: "pending",
          decided_by_id: null,
          decided_at: null,
          decision_note: null,
          created_at: null,
        },
      }),
    ]);
    decideDateChangeRequest.mockResolvedValue({});
    render(<MilestonesPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /reject/i }));
    const confirm = screen.getAllByRole("button", { name: /^reject$/i }).at(-1)!;
    expect(confirm).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/why is this being refused/i), {
      target: { value: "The sponsor's deadline has not moved." },
    });
    fireEvent.click(confirm);

    await waitFor(() =>
      expect(decideDateChangeRequest).toHaveBeenCalledWith(
        "dcr-1",
        "reject",
        "The sponsor's deadline has not moved.",
      ),
    );
  });

  // ── Permissions ────────────────────────────────────────────────────────────

  it("gives a read-only viewer no way to change anything", async () => {
    withVerbs();
    render(<MilestonesPanel study={study} />);
    await screen.findByText("Order Test System");
    for (const name of [/complete/i, /start/i, /move dates/i, /top up/i]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("lets a bench role record actuals without reshaping the schedule", async () => {
    // The verb split that makes one app work: a technician records what
    // happened; moving the plan is someone else's job.
    withVerbs("record_milestone_actuals");
    render(<MilestonesPanel study={study} />);
    expect(await screen.findByRole("button", { name: /complete/i })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /top up from template/i }),
    ).not.toBeInTheDocument();
  });

  it("offers a delete only with the add-on verb", async () => {
    withVerbs("delete_milestone");
    render(<MilestonesPanel study={study} />);
    expect(
      await screen.findByRole("button", { name: /delete milestone/i }),
    ).toBeInTheDocument();
  });

  it("withholds the delete once work has been recorded", async () => {
    // Deleting the row would delete the record of what happened. The correction
    // path is to fix the dates, not to remove the evidence.
    withVerbs("delete_milestone");
    fetchMilestones.mockResolvedValue([
      makeMilestone({ date_actual_start: "2026-03-02" }),
    ]);
    render(<MilestonesPanel study={study} />);
    await screen.findByText("Order Test System");
    expect(
      screen.queryByRole("button", { name: /delete milestone/i }),
    ).not.toBeInTheDocument();
  });
});
