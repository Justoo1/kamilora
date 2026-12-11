/**
 * The reports screen, against a mocked data layer.
 *
 * What is worth pinning: the as-of date is asked for rather than defaulted
 * silently, the request form adapts to what each report actually needs, and a
 * failed run is shown with its reason instead of disappearing — which is the
 * whole difference from the legacy in-request reports.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import ReportsPage from "@/app/(dashboard)/study-radar/reports/page";
import * as api from "@/lib/study-radar";
import type { ReportRun } from "@/lib/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchReportRuns: jest.fn(),
  fetchStudies: jest.fn(),
  queueReportRun: jest.fn(),
  executeReportRun: jest.fn(),
  deleteReportRun: jest.fn(),
  downloadReportArtifact: jest.fn(),
}));

let groups: { app_name: string; permissions: string[] }[] = [];

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "reviewer@test.com",
        full_name: "Test Reviewer",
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

function makeRun(overrides: Partial<ReportRun> = {}): ReportRun {
  return {
    id: "run-1",
    report_type: "wip_deferred_revenue",
    params: { as_of_date: "2026-06-15" },
    status: "succeeded",
    requested_by_id: "user-1",
    requested_at: "2026-06-15T09:00:00Z",
    started_at: "2026-06-15T09:00:01Z",
    finished_at: "2026-06-15T09:00:09Z",
    error_message: null,
    output_format: "xlsx",
    output_filename: "wip_deferred_revenue_2026-06-15_abc12345.xlsx",
    row_count: 12,
    previous_run_id: null,
    has_artifact: true,
    ...overrides,
  };
}

const fetchReportRuns = api.fetchReportRuns as jest.Mock;
const queueReportRun = api.queueReportRun as jest.Mock;
const executeReportRun = api.executeReportRun as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  withVerbs("run_reports", "manage_report_runs");
  fetchReportRuns.mockResolvedValue([]);
  (api.fetchStudies as jest.Mock).mockResolvedValue([]);
});

describe("ReportsPage", () => {
  it("says runs are kept when there are none yet", async () => {
    render(<ReportsPage />);
    expect(
      await screen.findByText(/no reports have been run/i),
    ).toBeInTheDocument();
  });

  it("lists a finished run with its as-of date and row count", async () => {
    fetchReportRuns.mockResolvedValue([makeRun()]);
    render(<ReportsPage />);

    const row = (await screen.findByText("WIP & Deferred Revenue")).closest("tr")!;
    expect(within(row).getByText("2026-06-15")).toBeInTheDocument();
    expect(within(row).getByText("12")).toBeInTheDocument();
    expect(within(row).getByText("succeeded")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: /download/i })).toBeInTheDocument();
  });

  it("shows a failed run with the reason it failed", async () => {
    // The whole difference from the legacy in-request reports: a failure leaves
    // evidence instead of a blank screen.
    fetchReportRuns.mockResolvedValue([
      makeRun({
        status: "failed",
        has_artifact: false,
        row_count: null,
        error_message: "KeyError: 'study_id'",
      }),
    ]);
    render(<ReportsPage />);

    expect(await screen.findByText("KeyError: 'study_id'")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /download/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
  });

  it("offers no retry on a run that succeeded", async () => {
    fetchReportRuns.mockResolvedValue([makeRun()]);
    render(<ReportsPage />);
    await screen.findByText("WIP & Deferred Revenue");
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  // ── Requesting ─────────────────────────────────────────────────────────────

  it("asks for an as-of date and explains why", async () => {
    render(<ReportsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /run a report/i }));

    expect(screen.getByLabelText(/as of/i)).toBeInTheDocument();
    expect(
      screen.getByText(/the same report run twice gives the same answer/i),
    ).toBeInTheDocument();
  });

  it("sends the as-of date with the request", async () => {
    queueReportRun.mockResolvedValue(makeRun({ status: "pending" }));
    render(<ReportsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /run a report/i }));

    fireEvent.change(screen.getByLabelText(/as of/i), {
      target: { value: "2026-03-31" },
    });
    fireEvent.click(screen.getByRole("button", { name: /queue it/i }));

    // Asserted on the first argument only: react-query passes its own context
    // as a second, which toHaveBeenCalledWith would insist on matching too.
    await waitFor(() => expect(queueReportRun).toHaveBeenCalled());
    expect(queueReportRun.mock.calls[0][0]).toEqual(
      expect.objectContaining({
        report_type: "wip_deferred_revenue",
        params: expect.objectContaining({ as_of_date: "2026-03-31" }),
      }),
    );
  });

  it("asks for a window only on the report that needs one", async () => {
    render(<ReportsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /run a report/i }));

    expect(screen.queryByLabelText(/window start/i)).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/^report/i), {
      target: { value: "predicted_revenue" },
    });
    expect(screen.getByLabelText(/window start/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/window end/i)).toBeInTheDocument();
  });

  it("will not queue a study report without a study", async () => {
    // The server refuses too. Catching it here means the run is never created,
    // rather than created and immediately failed.
    (api.fetchStudies as jest.Mock).mockResolvedValue([
      {
        id: "study-1",
        study_number: "2126-0011",
        title: "Rat tox",
        state: "uninitiated",
        status_id: null,
        sponsor_id: null,
        client_id: null,
        study_director_id: null,
        study_coordinator_id: null,
        is_glp: true,
        is_active: true,
        version: 1,
      },
    ]);
    render(<ReportsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /run a report/i }));

    fireEvent.change(screen.getByLabelText(/^report/i), {
      target: { value: "study_financial" },
    });
    expect(screen.getByRole("button", { name: /queue it/i })).toBeDisabled();

    // The study list is fetched only once a report needs it, so wait for the
    // option to exist — a select with no matching option keeps its placeholder.
    const picker = await screen.findByLabelText(/^study/i);
    await waitFor(() =>
      expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1),
    );
    fireEvent.change(picker, { target: { value: "study-1" } });
    expect(screen.getByRole("button", { name: /queue it/i })).toBeEnabled();
  });

  it("offers the archived variant as a flag, not a separate report", async () => {
    render(<ReportsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /run a report/i }));

    const options = within(screen.getByLabelText(/^report/i))
      .getAllByRole("option")
      .map((o) => o.textContent);
    expect(options).toContain("Master Study Schedule");
    expect(options).not.toContain("Master Study Schedule (Archived)");

    fireEvent.change(screen.getByLabelText(/^report/i), {
      target: { value: "master_study_schedule" },
    });
    expect(screen.getByLabelText(/archived studies only/i)).toBeInTheDocument();
  });

  // ── Permissions ────────────────────────────────────────────────────────────

  it("refuses the page to someone without run_reports", async () => {
    withVerbs();
    render(<ReportsPage />);
    expect(await screen.findByText(/reports are restricted/i)).toBeInTheDocument();
  });

  it("lets a reviewer run reports without managing them", async () => {
    // Deleting a run changes what the next delta comparison reads, so it is a
    // separate verb.
    withVerbs("run_reports");
    fetchReportRuns.mockResolvedValue([makeRun({ status: "failed", has_artifact: false, error_message: "boom" })]);
    render(<ReportsPage />);

    expect(await screen.findByRole("button", { name: /run a report/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /delete run/i })).not.toBeInTheDocument();
    expect(executeReportRun).not.toHaveBeenCalled();
  });
});
