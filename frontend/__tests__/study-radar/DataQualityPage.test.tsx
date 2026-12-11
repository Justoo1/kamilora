/**
 * The data-quality screen, against a mocked data layer.
 *
 * The behaviour worth pinning is the triage: errors expanded and warnings
 * collapsed, a clean check shown as clean rather than hidden, and every finding
 * linked to the study it is about — a finding you cannot act on is a finding
 * nobody acts on.
 */

import { fireEvent, render, screen, within } from "@/test-utils";
import DataQualityPage from "@/app/(dashboard)/study-radar/data-quality/page";
import * as api from "@/lib/study-radar";
import type { DataQualityCheck } from "@/lib/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchDataQuality: jest.fn(),
}));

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
        groups: [{ app_name: "study_radar", permissions: ["read"] }],
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

const fetchDataQuality = api.fetchDataQuality as jest.Mock;

function clean(code: string, title: string): DataQualityCheck {
  return {
    code,
    title,
    severity: "error",
    explanation: "Nothing to do.",
    count: 0,
    rows: [],
  };
}

const UNBILLED: DataQualityCheck = {
  code: "studies_without_billing",
  title: "Studies with a value but no billing schedule",
  severity: "error",
  explanation:
    "These will never appear on the invoice queue, so the work is done and nobody is billed.",
  count: 1,
  rows: [
    {
      study_id: "study-1",
      study_number: "2126-0011",
      title: "Rat tox",
      study_value: "50000.00",
    },
  ],
};

const UNTIDY: DataQualityCheck = {
  code: "milestones_without_dates",
  title: "Milestones with no dates",
  severity: "warning",
  explanation: "These do not appear on the calendar or the Gantt.",
  count: 2,
  rows: [
    { milestone_id: "m-1", study_id: "study-1", sequence: 10 },
    { milestone_id: "m-2", study_id: "study-2", sequence: 20 },
  ],
};

beforeEach(() => {
  jest.clearAllMocks();
  fetchDataQuality.mockResolvedValue([]);
});

describe("DataQualityPage", () => {
  it("says so when every check is clean", async () => {
    fetchDataQuality.mockResolvedValue([
      clean("a", "Studies with no milestones"),
      clean("b", "Status percentages do not sum to 100"),
    ]);
    render(<DataQualityPage />);
    expect(await screen.findByText(/everything checks out/i)).toBeInTheDocument();
    expect(screen.getByText(/all 2 checks came back clean/i)).toBeInTheDocument();
  });

  it("leads with how many checks found something that makes a number wrong", async () => {
    fetchDataQuality.mockResolvedValue([UNBILLED, UNTIDY]);
    render(<DataQualityPage />);
    expect(
      await screen.findByText(/1 check\(s\) found something that will make a number wrong/i),
    ).toBeInTheDocument();
  });

  it("distinguishes untidy from wrong", async () => {
    // A screen that shouts equally about both gets ignored.
    fetchDataQuality.mockResolvedValue([UNTIDY]);
    render(<DataQualityPage />);
    expect(
      await screen.findByText(/nothing is wrong, but some things are untidy/i),
    ).toBeInTheDocument();
  });

  it("expands an error but leaves a warning collapsed", async () => {
    fetchDataQuality.mockResolvedValue([UNBILLED, UNTIDY]);
    render(<DataQualityPage />);

    // The error's rows are visible without a click.
    expect(await screen.findByText("2126-0011")).toBeInTheDocument();
    // The warning's are not.
    expect(screen.queryByText("Sequence")).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("Milestones with no dates"));
    expect(screen.getByText("Sequence")).toBeInTheDocument();
  });

  it("shows a clean check as clean rather than hiding it", async () => {
    // "We checked and it was fine" is information too.
    fetchDataQuality.mockResolvedValue([
      UNBILLED,
      clean("status_ladder_unbalanced", "Status percentages do not sum to 100"),
    ]);
    render(<DataQualityPage />);

    const card = (
      await screen.findByText("Status percentages do not sum to 100")
    ).closest("div")!;
    expect(within(card).getByText("none")).toBeInTheDocument();
  });

  it("links every finding to the study it is about", async () => {
    fetchDataQuality.mockResolvedValue([UNBILLED]);
    render(<DataQualityPage />);

    const link = await screen.findByRole("link", { name: /open study/i });
    expect(link).toHaveAttribute("href", "/study-radar/studies/study-1");
  });

  it("does not show raw ids as columns", async () => {
    // They are for links, not for reading.
    fetchDataQuality.mockResolvedValue([UNBILLED]);
    render(<DataQualityPage />);
    await screen.findByText("2126-0011");
    expect(screen.queryByText("Study ID")).not.toBeInTheDocument();
    expect(screen.queryByText("study-1")).not.toBeInTheDocument();
  });
});
