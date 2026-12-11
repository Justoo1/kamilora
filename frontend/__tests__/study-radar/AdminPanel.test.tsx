/**
 * Admin, against a mocked data layer.
 *
 * Only the fields actually ported from the legacy Admin tab are under test
 * here — see the component's own docstring for what was deliberately left
 * out (status_id, trigger_date, is_updated, sequential_number, company_id).
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { AdminPanel } from "@/components/study-radar/AdminPanel";
import * as api from "@/lib/study-radar";
import { makeFullStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchMilestoneTemplates: jest.fn(),
  updateStudy: jest.fn(),
}));

let groups: { app_name: string; permissions: string[] }[] = [];

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "admin@test.com",
        full_name: "Test Admin",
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

const study = makeFullStudy({
  financials: {
    currency: "USD",
    base_study_value: "125000.00",
    change_order_value: "0.00",
    study_value: "125000.00",
    unapplied_advance_balance: "0.00",
    is_accounting_information_verified: false,
    revenue_account_id: null,
  },
});

const fetchMilestoneTemplates = api.fetchMilestoneTemplates as jest.Mock;
const updateStudy = api.updateStudy as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  withVerbs("update");
  fetchMilestoneTemplates.mockResolvedValue([
    { id: "tpl-1", code: "standard", name: "Standard", study_type_id: null, is_default_for_type: true, is_active: true, lines: [] },
  ]);
  updateStudy.mockResolvedValue({ ...study, version: study.version + 1 });
});

describe("AdminPanel", () => {
  it("offers the milestone template and the two verification flags", async () => {
    render(<AdminPanel study={study} />);
    expect(await screen.findByLabelText(/default milestone template/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/exclude from master study schedule/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/accounting information verified/i)).toBeInTheDocument();
  });

  it("saves the default milestone template under `schedule`", async () => {
    render(<AdminPanel study={study} />);

    const select = await screen.findByLabelText(/default milestone template/i);
    await waitFor(() =>
      expect(select.querySelectorAll("option").length).toBeGreaterThan(1),
    );
    fireEvent.change(select, { target: { value: "tpl-1" } });

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(updateStudy.mock.calls[0][1]).toEqual(
      expect.objectContaining({
        schedule: { milestone_template_id: "tpl-1" },
      }),
    );
  });

  it("saves accounting verification under `financials`", async () => {
    render(<AdminPanel study={study} />);

    fireEvent.click(await screen.findByLabelText(/accounting information verified/i));

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(updateStudy.mock.calls[0][1]).toEqual(
      expect.objectContaining({
        financials: { is_accounting_information_verified: true },
      }),
    );
  });

  it("hides the accounting flag entirely when financials were withheld", async () => {
    // `financials: null` means "not permitted", not "not loaded" — the server
    // omits the block rather than sending it for the client to hide.
    render(<AdminPanel study={{ ...study, financials: null }} />);
    await screen.findByLabelText(/default milestone template/i);
    expect(
      screen.queryByLabelText(/accounting information verified/i),
    ).not.toBeInTheDocument();
  });

  it("disables every control for a caller without update rights", async () => {
    withVerbs();
    render(<AdminPanel study={study} />);
    expect(await screen.findByLabelText(/default milestone template/i)).toBeDisabled();
    expect(screen.getByLabelText(/exclude from master study schedule/i)).toBeDisabled();
    expect(screen.getByLabelText(/accounting information verified/i)).toBeDisabled();
  });
});
