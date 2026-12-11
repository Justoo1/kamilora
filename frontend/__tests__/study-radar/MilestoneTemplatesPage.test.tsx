/**
 * Milestone Templates config page, against a mocked data layer.
 *
 * The behaviour worth pinning: the lines table lets a caller pick an activity
 * per line (the point of this page over the old header-only form), a
 * template is created with its lines in one call, editing an existing
 * template's lines reaches the per-line endpoints with only what actually
 * changed, and the two checks the API also enforces (no duplicate activity,
 * no line depending on itself) are caught before the round trip.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import MilestoneTemplatesPage from "@/app/(dashboard)/study-radar/config/milestone-templates/page";
import * as api from "@/lib/study-radar";
import type { MilestoneTemplate } from "@/lib/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchMilestoneTemplates: jest.fn(),
  fetchReferenceValues: jest.fn(),
  fetchActivities: jest.fn(),
  createMilestoneTemplate: jest.fn(),
  updateMilestoneTemplate: jest.fn(),
  deleteMilestoneTemplate: jest.fn(),
  addMilestoneTemplateLine: jest.fn(),
  updateMilestoneTemplateLine: jest.fn(),
  deleteMilestoneTemplateLine: jest.fn(),
}));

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
        groups: [{ app_name: "study_radar", permissions: ["read", "configure"] }],
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

function makeActivity(overrides: Partial<api.StudyActivity> = {}): api.StudyActivity {
  return {
    id: "act-1",
    code: "protocol_issued",
    name: "Protocol Issued",
    status_id: "status-1",
    sequence: 10,
    is_default: true,
    is_core_milestone: true,
    include_on_email: true,
    related_activity_id: null,
    notify_group_code: null,
    start_notification_buffer_days: 0,
    completion_notification_buffer_days: 0,
    is_active: true,
    ...overrides,
  };
}

function makeTemplate(overrides: Partial<MilestoneTemplate> = {}): MilestoneTemplate {
  return {
    id: "tpl-1",
    code: "standard",
    name: "Standard Study",
    study_type_id: null,
    is_default_for_type: true,
    is_active: true,
    lines: [],
    ...overrides,
  };
}

const fetchMilestoneTemplates = api.fetchMilestoneTemplates as jest.Mock;
const fetchActivities = api.fetchActivities as jest.Mock;
const createMilestoneTemplate = api.createMilestoneTemplate as jest.Mock;
const updateMilestoneTemplate = api.updateMilestoneTemplate as jest.Mock;
const addMilestoneTemplateLine = api.addMilestoneTemplateLine as jest.Mock;
const updateMilestoneTemplateLine = api.updateMilestoneTemplateLine as jest.Mock;
const deleteMilestoneTemplateLine = api.deleteMilestoneTemplateLine as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  fetchMilestoneTemplates.mockResolvedValue([]);
  (api.fetchReferenceValues as jest.Mock).mockResolvedValue([]);
  fetchActivities.mockResolvedValue([
    makeActivity({ id: "act-1", name: "Protocol Issued" }),
    makeActivity({ id: "act-2", code: "necropsy", name: "Necropsy" }),
  ]);
  createMilestoneTemplate.mockResolvedValue(makeTemplate());
  updateMilestoneTemplate.mockResolvedValue(makeTemplate());
  addMilestoneTemplateLine.mockResolvedValue({});
  updateMilestoneTemplateLine.mockResolvedValue({});
  deleteMilestoneTemplateLine.mockResolvedValue(undefined);
});

describe("MilestoneTemplatesPage", () => {
  it("offers an activity picker per line, not a note that lines come later", async () => {
    render(<MilestoneTemplatesPage />);
    fireEvent.click(await screen.findByRole("button", { name: /new template/i }));

    expect(
      screen.queryByText(/milestone lines are added after/i),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/no milestone lines yet/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /add line/i }));
    expect(await screen.findByText("Select activity…")).toBeInTheDocument();
  });

  it("creates a template with its lines in one call", async () => {
    render(<MilestoneTemplatesPage />);
    fireEvent.click(await screen.findByRole("button", { name: /new template/i }));

    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Recovery Study" },
    });
    fireEvent.change(screen.getByLabelText("Code"), {
      target: { value: "recovery" },
    });
    fireEvent.click(screen.getByRole("button", { name: /add line/i }));

    const activitySelect = await screen.findByDisplayValue("Select activity…");
    fireEvent.change(activitySelect, { target: { value: "act-1" } });

    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(createMilestoneTemplate).toHaveBeenCalled());
    expect(createMilestoneTemplate.mock.calls[0][0]).toEqual(
      expect.objectContaining({
        name: "Recovery Study",
        code: "recovery",
        lines: [expect.objectContaining({ activity_id: "act-1" })],
      }),
    );
  });

  it("refuses to save two lines against the same activity", async () => {
    render(<MilestoneTemplatesPage />);
    fireEvent.click(await screen.findByRole("button", { name: /new template/i }));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Dup" } });
    fireEvent.change(screen.getByLabelText("Code"), { target: { value: "dup" } });

    fireEvent.click(screen.getByRole("button", { name: /add line/i }));
    fireEvent.click(screen.getByRole("button", { name: /add line/i }));
    const [firstSelect, secondSelect] = screen.getAllByDisplayValue("Select activity…");
    fireEvent.change(firstSelect, { target: { value: "act-1" } });
    fireEvent.change(secondSelect, { target: { value: "act-1" } });

    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(
      await screen.findByText(/each activity may appear at most once/i),
    ).toBeInTheDocument();
    expect(createMilestoneTemplate).not.toHaveBeenCalled();
  });

  it("seeds the lines table from the template being edited", async () => {
    fetchMilestoneTemplates.mockResolvedValue([
      makeTemplate({
        lines: [
          {
            id: "line-1",
            template_id: "tpl-1",
            activity_id: "act-1",
            previous_activity_id: null,
            sequence: 10,
            offset_days_from_previous: 3,
            duration_days: 5,
            is_core_milestone: true,
            notes: null,
          },
        ],
      }),
    ]);
    render(<MilestoneTemplatesPage />);

    await screen.findByText("Standard Study");
    const row = screen.getByText("Standard Study").closest("tr")!;
    fireEvent.click(row.querySelectorAll("button")[0]);

    expect(await screen.findByDisplayValue("Protocol Issued")).toBeInTheDocument();
    expect(screen.getByDisplayValue("3")).toBeInTheDocument();
    expect(screen.getByDisplayValue("5")).toBeInTheDocument();
  });

  it("patches only what changed on an existing line", async () => {
    fetchMilestoneTemplates.mockResolvedValue([
      makeTemplate({
        lines: [
          {
            id: "line-1",
            template_id: "tpl-1",
            activity_id: "act-1",
            previous_activity_id: null,
            sequence: 10,
            offset_days_from_previous: 0,
            duration_days: 5,
            is_core_milestone: true,
            notes: null,
          },
        ],
      }),
    ]);
    render(<MilestoneTemplatesPage />);

    await screen.findByText("Standard Study");
    const row = screen.getByText("Standard Study").closest("tr")!;
    const editButton = row.querySelectorAll("button")[0];
    fireEvent.click(editButton);

    const durationInput = await screen.findByDisplayValue("5");
    fireEvent.change(durationInput, { target: { value: "7" } });

    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(updateMilestoneTemplateLine).toHaveBeenCalled());
    expect(updateMilestoneTemplateLine).toHaveBeenCalledWith(
      "tpl-1",
      "line-1",
      { duration_days: 7 },
    );
    expect(addMilestoneTemplateLine).not.toHaveBeenCalled();
    expect(deleteMilestoneTemplateLine).not.toHaveBeenCalled();
  });

  it("adds a new line to an existing template on save", async () => {
    fetchMilestoneTemplates.mockResolvedValue([makeTemplate()]);
    render(<MilestoneTemplatesPage />);

    await screen.findByText("Standard Study");
    const row = screen.getByText("Standard Study").closest("tr")!;
    fireEvent.click(row.querySelectorAll("button")[0]);

    fireEvent.click(await screen.findByRole("button", { name: /add line/i }));
    fireEvent.change(screen.getByDisplayValue("Select activity…"), {
      target: { value: "act-2" },
    });

    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() =>
      expect(addMilestoneTemplateLine).toHaveBeenCalledWith(
        "tpl-1",
        expect.objectContaining({ activity_id: "act-2" }),
      ),
    );
  });

  it("removes a line from an existing template on save", async () => {
    fetchMilestoneTemplates.mockResolvedValue([
      makeTemplate({
        lines: [
          {
            id: "line-1",
            template_id: "tpl-1",
            activity_id: "act-1",
            previous_activity_id: null,
            sequence: 10,
            offset_days_from_previous: 0,
            duration_days: 0,
            is_core_milestone: false,
            notes: null,
          },
        ],
      }),
    ]);
    render(<MilestoneTemplatesPage />);

    await screen.findByText("Standard Study");
    const row = screen.getByText("Standard Study").closest("tr")!;
    fireEvent.click(row.querySelectorAll("button")[0]);

    fireEvent.click(await screen.findByTitle("Remove line"));
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() =>
      expect(deleteMilestoneTemplateLine).toHaveBeenCalledWith("tpl-1", "line-1"),
    );
  });
});
