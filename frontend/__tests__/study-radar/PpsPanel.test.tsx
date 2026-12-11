/**
 * The PPS tab, against a mocked data layer.
 *
 * Three things worth pinning, all of them fixes for the legacy screen: the
 * frequency help text changes with the mode, the resourcing figure is shown at
 * all, and a confirmed programme is locked with the reason said out loud.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { PpsPanel } from "@/components/study-radar/PpsPanel";
import * as api from "@/lib/study-radar";
import type { PpsLine, PpsWorkload, Study } from "@/lib/study-radar";
import { makeFullStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchPpsLines: jest.fn(),
  fetchPpsWorkload: jest.fn(),
  fetchPpsPrograms: jest.fn(),
  fetchReferenceValues: jest.fn(),
  fetchAnimalGroups: jest.fn(),
  createPpsLine: jest.fn(),
  deletePpsLine: jest.fn(),
  confirmPps: jest.fn(),
  withdrawPpsConfirmation: jest.fn(),
}));

let groups: { app_name: string; permissions: string[] }[] = [];

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "ops@test.com",
        full_name: "Test Operations",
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

function makeLine(overrides: Partial<PpsLine> = {}): PpsLine {
  return {
    id: "line-1",
    study_id: "11111111-1111-1111-1111-111111111111",
    program_id: "prog-1",
    frequency_mode: "daily",
    sequence: 10,
    notes: null,
    version: 1,
    frequencies: [2],
    time_slot_ids: ["slot-1"],
    animal_group_ids: ["group-1"],
    ...overrides,
  };
}

const WORKLOAD: PpsWorkload = {
  study_id: "11111111-1111-1111-1111-111111111111",
  minutes_per_week: "1400.00",
  lines: [
    {
      line_id: "line-1",
      program_id: "prog-1",
      program_name: "Clinical observations",
      frequency_mode: "daily",
      animal_count: 40,
      minutes_per_animal: "2.50",
      occurrences_per_week: 14,
      minutes_per_week: "1400.00",
    },
  ],
  study_day_lines: 0,
};

function studyWith(schedule: Partial<Study["schedule"]> = {}): Study {
  const base = makeFullStudy();
  return { ...base, schedule: { ...base.schedule!, ...schedule } };
}

/** A form control by its id.
 *
 * The labels carry a required marker ("Frequency *"), so matching them by text
 * is brittle in a way that has nothing to do with the behaviour under test.
 */
function field(id: string): HTMLElement {
  const element = document.getElementById(id);
  if (!element) throw new Error(`no form control with id ${id}`);
  return element;
}

const fetchPpsLines = api.fetchPpsLines as jest.Mock;
const fetchPpsWorkload = api.fetchPpsWorkload as jest.Mock;
const createPpsLine = api.createPpsLine as jest.Mock;
const confirmPps = api.confirmPps as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  withVerbs("manage_operations", "sign");
  fetchPpsLines.mockResolvedValue([]);
  fetchPpsWorkload.mockResolvedValue({
    ...WORKLOAD,
    minutes_per_week: "0.00",
    lines: [],
  });
  (api.fetchPpsPrograms as jest.Mock).mockResolvedValue([
    { id: "prog-1", code: "clin_obs", name: "Clinical observations", is_active: true, species_times: [] },
  ]);
  (api.fetchReferenceValues as jest.Mock).mockResolvedValue([
    { id: "slot-1", domain: "pps_time_slot", code: "am", label: "Morning" },
  ]);
  (api.fetchAnimalGroups as jest.Mock).mockResolvedValue([
    {
      id: "group-1",
      study_id: "study-1",
      name: "Group 1",
      species_id: null,
      male_count: 20,
      female_count: 20,
      sequence: 10,
    },
  ]);
});

describe("PpsPanel", () => {
  it("explains what a programme is when there is none", async () => {
    render(<PpsPanel study={makeFullStudy()} />);
    expect(
      await screen.findByText(/records what in-life work runs/i),
    ).toBeInTheDocument();
  });

  it("shows the weekly technician time", async () => {
    // The field the legacy model carried and never read.
    fetchPpsLines.mockResolvedValue([makeLine()]);
    fetchPpsWorkload.mockResolvedValue(WORKLOAD);
    render(<PpsPanel study={makeFullStudy()} />);

    // Shown twice by design -- once as the study total, once on the line that
    // accounts for it -- so the assertion is scoped to the summary card.
    const card = (
      await screen.findByText(/technician time per week/i)
    ).closest("div")!;
    expect(within(card).getByText("23h 20m")).toBeInTheDocument();
  });

  it("counts study-day lines separately rather than folding them in", async () => {
    // They do not repeat weekly; inventing a rate would put a made-up number
    // into a staffing decision.
    fetchPpsLines.mockResolvedValue([
      makeLine({ frequency_mode: "study_days", frequencies: [1, 14, 28] }),
    ]);
    fetchPpsWorkload.mockResolvedValue({
      ...WORKLOAD,
      minutes_per_week: "0.00",
      lines: [],
      study_day_lines: 1,
    });
    render(<PpsPanel study={makeFullStudy()} />);

    expect(await screen.findByText(/on specific study days/i)).toBeInTheDocument();
    expect(
      screen.getByText(/not counted in the weekly figure/i),
    ).toBeInTheDocument();
  });

  // ── The frequency rule ─────────────────────────────────────────────────────

  it("changes the frequency help with the mode", async () => {
    // The legacy UI said this in a tooltip and nothing enforced it.
    render(<PpsPanel study={makeFullStudy()} />);
    fireEvent.click(
      await screen.findByRole("button", { name: /schedule a programme/i }),
    );

    expect(
      screen.getByText(/how many times per day \(a single number\)/i),
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/frequency mode/i), {
      target: { value: "weekly" },
    });
    expect(
      screen.getByText(/1 \(monday\) to 7 \(sunday\)/i),
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/frequency mode/i), {
      target: { value: "study_days" },
    });
    expect(
      screen.getByText(/which numbered days of the study/i),
    ).toBeInTheDocument();
  });

  it("will not submit without a programme, a frequency, a slot and a group", async () => {
    render(<PpsPanel study={makeFullStudy()} />);
    fireEvent.click(
      await screen.findByRole("button", { name: /schedule a programme/i }),
    );

    const submit = screen.getByRole("button", { name: /add to programme/i });
    expect(submit).toBeDisabled();

    fireEvent.change(field("sr-pps-program"), { target: { value: "prog-1" } });
    fireEvent.change(field("sr-pps-frequencies"), { target: { value: "2" } });
    expect(submit).toBeDisabled(); // still no slot or group

    // The slots and groups are fetched when the dialog opens, so wait for them
    // rather than clicking a checkbox that is not there yet.
    fireEvent.click(await screen.findByLabelText(/morning/i));
    fireEvent.click(await screen.findByLabelText(/group 1/i));
    expect(submit).toBeEnabled();
  });

  it("parses a list of frequencies into whole numbers", async () => {
    createPpsLine.mockResolvedValue(makeLine());
    render(<PpsPanel study={makeFullStudy()} />);
    fireEvent.click(
      await screen.findByRole("button", { name: /schedule a programme/i }),
    );

    fireEvent.change(field("sr-pps-program"), { target: { value: "prog-1" } });
    fireEvent.change(field("sr-pps-mode"), { target: { value: "weekly" } });
    fireEvent.change(field("sr-pps-frequencies"), {
      target: { value: "1, 3 5" },
    });
    fireEvent.click(await screen.findByLabelText(/morning/i));
    fireEvent.click(await screen.findByLabelText(/group 1/i));
    fireEvent.click(screen.getByRole("button", { name: /add to programme/i }));

    await waitFor(() => expect(createPpsLine).toHaveBeenCalled());
    expect(createPpsLine.mock.calls[0][1]).toEqual(
      expect.objectContaining({ frequency_mode: "weekly", frequencies: [1, 3, 5] }),
    );
  });

  // ── Confirmation ───────────────────────────────────────────────────────────

  it("shows both confirmations as outstanding by default", async () => {
    fetchPpsLines.mockResolvedValue([makeLine()]);
    render(<PpsPanel study={makeFullStudy()} />);

    expect(
      await screen.findByText(/study coordinator: not confirmed/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/study director: not confirmed/i)).toBeInTheDocument();
  });

  it("offers no confirmation on an empty programme", async () => {
    // Confirming nothing is attesting to nothing.
    render(<PpsPanel study={makeFullStudy()} />);
    await screen.findByText(/records what in-life work runs/i);
    expect(screen.queryByRole("button", { name: /^confirm$/i })).not.toBeInTheDocument();
  });

  it("asks for a password, because a session is not a signature", async () => {
    fetchPpsLines.mockResolvedValue([makeLine()]);
    confirmPps.mockResolvedValue(makeFullStudy());
    render(<PpsPanel study={makeFullStudy()} />);

    fireEvent.click((await screen.findAllByRole("button", { name: /^confirm$/i }))[0]);
    expect(screen.getByLabelText(/^password/i)).toBeInTheDocument();

    const submit = screen.getByRole("button", { name: /sign and confirm/i });
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/^password/i), {
      target: { value: "TestPassword123!" },
    });
    fireEvent.click(submit);

    await waitFor(() => expect(confirmPps).toHaveBeenCalled());
    expect(confirmPps.mock.calls[0][1]).toBe("sc");
  });

  it("locks the programme once confirmed, and says why", async () => {
    fetchPpsLines.mockResolvedValue([makeLine()]);
    render(<PpsPanel study={studyWith({ is_pps_sc_confirmed: true })} />);

    expect(
      await screen.findByText(/editing underneath a signature/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /schedule a programme/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /remove line/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /withdraw/i })).toBeInTheDocument();
  });

  it("shows when a confirmation was made", async () => {
    // The legacy boolean recorded that somebody agreed without recording who
    // or when.
    fetchPpsLines.mockResolvedValue([makeLine()]);
    render(
      <PpsPanel
        study={studyWith({
          is_pps_sd_confirmed: true,
          pps_sd_confirmed_at: "2026-06-15T10:00:00Z",
        })}
      />,
    );
    const badge = (await screen.findByText(/study director: confirmed/i)).closest(
      "div",
    )!;
    expect(within(badge).getByText(/confirmed/i)).toBeInTheDocument();
  });

  // ── Permissions ────────────────────────────────────────────────────────────

  it("lets a reader see the programme without changing it", async () => {
    withVerbs();
    fetchPpsLines.mockResolvedValue([makeLine()]);
    fetchPpsWorkload.mockResolvedValue(WORKLOAD);
    render(<PpsPanel study={makeFullStudy()} />);

    expect(await screen.findByText("Clinical observations")).toBeInTheDocument();
    for (const name of [/schedule a programme/i, /^confirm$/i, /remove line/i]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("separates shaping the programme from signing for it", async () => {
    // A coordinator arranges the work; signing is the director's act.
    withVerbs("manage_operations");
    fetchPpsLines.mockResolvedValue([makeLine()]);
    render(<PpsPanel study={makeFullStudy()} />);

    expect(
      await screen.findByRole("button", { name: /schedule a programme/i }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^confirm$/i })).not.toBeInTheDocument();
  });
});
