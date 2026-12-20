/**
 * Phase 15c: Start your school, the set-up wizard's rules, an operator's
 * New school form and the launcher's "Finish setting up".
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";

import { newSchoolProblems } from "@/components/tenants/NewSchoolForm";
import { SetupPrompt } from "@/components/tenants/SetupPrompt";
import { StartSchool } from "@/components/tenants/StartSchool";
import {
  isBlankRow,
  staffBody,
  staffProblems,
  suggestYear,
  yearProblems,
  type StaffRow,
} from "@/components/tenants/setup-logic";
import { EMPTY_START, cleanCode, startProblems } from "@/components/tenants/start-logic";
import { ApiError } from "@/lib/api-client";
import { placeProblems, planStartText, type SignupInfo } from "@/lib/tenants";

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: mockReplace, back: jest.fn() }),
}));

const mockStartSession = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ startSession: mockStartSession }),
}));

const mockGetInfo = jest.fn();
const mockStart = jest.fn();
const mockVerify = jest.fn();
const mockResend = jest.fn();
jest.mock("@/lib/tenants", () => ({
  ...jest.requireActual("@/lib/tenants"),
  getSignupInfo: () => mockGetInfo(),
  startSignup: (body: unknown) => mockStart(body),
  verifySignup: (id: string, code: string) => mockVerify(id, code),
  resendSignup: (id: string) => mockResend(id),
}));

const GOOD = {
  ...EMPTY_START,
  school_name: "Hilltop Academy",
  country: "gh",
  level: "basic",
  full_name: "Ama Mensah",
  email: "ama@hilltop.test",
  password: "Str0ng!Passw0rd",
  password_confirm: "Str0ng!Passw0rd",
};

const INFO: SignupInfo = {
  open: true,
  plans: [
    {
      id: "plan-1",
      name: "Starter",
      description: null,
      period_months: 12,
      trial_days: 30,
      base_price: "100.00",
      per_student_price: "5.00",
      max_students: null,
      is_free: false,
      currency: "GHS",
    },
  ],
  default_plan_id: "plan-1",
  countries: [{ key: "gh", label: "Ghana", currency: "GHS", timezone: "Africa/Accra", date_format: "DD/MM/YYYY" }],
  levels: [{ key: "basic", label: "Basic school (KG to JHS)" }],
  date_formats: ["DD/MM/YYYY", "YYYY-MM-DD"],
  form_token: "signed-token",
  turnstile_site_key: null,
};

beforeEach(() => {
  jest.clearAllMocks();
});

// ── Rules ─────────────────────────────────────────────────────────────────────

describe("Start your school's rules", () => {
  it("lists every problem at once", () => {
    const problems = startProblems(EMPTY_START);
    expect(Object.keys(problems).sort()).toEqual(
      ["country", "email", "full_name", "level", "password", "password_confirm", "school_name"].sort(),
    );
  });

  it("accepts a complete form", () => {
    expect(startProblems(GOOD)).toEqual({});
  });

  it("names what a weak password lacks and a mismatch", () => {
    const problems = startProblems({ ...GOOD, password: "short", password_confirm: "other" });
    expect(problems.password).toMatch(/at least 12 characters/);
    expect(problems.password_confirm).toBe("The two passwords don't match.");
  });

  it("asks for the place when the country is Other", () => {
    const problems = placeProblems({ country: "other", country_name: " ", currency: "us", timezone: "", date_format: "" });
    expect(Object.keys(problems).sort()).toEqual(["country_name", "currency", "date_format", "timezone"]);
    expect(placeProblems({ country: "gh", country_name: "", currency: "", timezone: "", date_format: "" })).toEqual({});
  });

  it("keeps four digits of a code", () => {
    expect(cleanCode(" 12a3-45")).toBe("1234");
  });

  it("says how a plan starts", () => {
    expect(planStartText({ trial_days: 30, is_free: false })).toBe("30-day free trial");
    expect(planStartText({ trial_days: 0, is_free: true })).toBe("Free");
  });
});

describe("The set-up wizard's rules", () => {
  it("suggests a September year in Ghana, the running one before June", () => {
    expect(suggestYear("2026-10-04", "Ghana").name).toBe("2026/27");
    const spring = suggestYear("2026-03-10", "Ghana");
    expect(spring.name).toBe("2025/26");
    expect(spring.start_date).toBe("2025-09-01");
    expect(spring.terms).toHaveLength(3);
    expect(yearProblems(spring)).toEqual({});
  });

  it("suggests a calendar year in Kenya, and semesters in the United States", () => {
    const kenya = suggestYear("2026-03-10", "Kenya");
    expect(kenya.name).toBe("2026");
    expect(kenya.start_date).toBe("2026-01-06");
    expect(suggestYear("2026-09-10", "Kenya").name).toBe("2027");
    expect(yearProblems(kenya)).toEqual({});
    const us = suggestYear("2026-09-10", "United States");
    expect(us.terms.map((t) => t.name)).toEqual(["Fall semester", "Spring semester"]);
    expect(yearProblems(us)).toEqual({});
  });

  it("finds a term out of order, outside the year or overlapping another", () => {
    const year = suggestYear("2026-03-10", "Ghana");
    const bad = {
      ...year,
      end_date: year.start_date,
      terms: [
        { name: "Term 1", start_date: "2025-09-01", end_date: "2025-08-01" },
        { name: "Term 2", start_date: "2024-01-01", end_date: "2024-02-01" },
        { name: "", start_date: "", end_date: "" },
      ],
    };
    const problems = yearProblems(bad);
    expect(problems.end_date).toBe("End date must be after Start date.");
    expect(problems["terms.0.end_date"]).toMatch(/on or after Start date/);
    expect(problems["terms.2.name"]).toBe("Name is required.");

    const overlapping = {
      ...year,
      terms: [
        { name: "Term 1", start_date: "2025-09-01", end_date: "2025-12-18" },
        { name: "Term 2", start_date: "2025-12-01", end_date: "2026-03-01" },
      ],
    };
    expect(yearProblems(overlapping)["terms.1.start_date"]).toBe("Overlaps Term 1.");

    const outside = { ...year, terms: [{ name: "Term 1", start_date: "2025-08-01", end_date: "2025-12-18" }] };
    expect(yearProblems(outside)["terms.0.start_date"]).toBe("The term must fall within the school year.");
  });

  it("checks staff rows, skipping blank ones and catching a repeated address", () => {
    const rows: StaffRow[] = [
      { key: 1, full_name: "Yaw Boateng", email: "yaw@school.test", role: "teacher" },
      { key: 2, full_name: "", email: "", role: "teacher" },
      { key: 3, full_name: "", email: "YAW@school.test ", role: "bursar" },
      { key: 4, full_name: "Efua", email: "not-an-email", role: "administrator" },
    ];
    expect(isBlankRow(rows[1])).toBe(true);
    expect(staffProblems(rows)).toEqual({
      "3.full_name": "Name is required.",
      "3.email": "This address is on another row.",
      "4.email": "Enter an email address, like name@example.org.",
    });
    expect(staffBody(rows)).toHaveLength(3);
    expect(staffBody(rows)[0]).toEqual({ full_name: "Yaw Boateng", email: "yaw@school.test", role: "teacher" });
  });

  it("checks the operator's New school form at once", () => {
    const problems = newSchoolProblems({
      school_name: "",
      country: "",
      country_name: "",
      currency: "",
      timezone: "",
      date_format: "",
      level: "",
      plan_id: null,
      admin_name: "",
      admin_email: "x@",
    });
    expect(Object.keys(problems).sort()).toEqual(["admin_email", "admin_name", "country", "level", "school_name"]);
  });
});

// ── Pages ─────────────────────────────────────────────────────────────────────

function fill(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

async function pick(fieldId: string, optionLabel: string) {
  const field = document.getElementById(fieldId);
  if (!field) throw new Error(`no field ${fieldId}`);
  fireEvent.click(field);
  fireEvent.mouseDown(await screen.findByText(optionLabel));
}

describe("Start your school", () => {
  it("says so when sign-up is closed", async () => {
    mockGetInfo.mockResolvedValue({ ...INFO, open: false });
    render(<StartSchool />);
    expect(await screen.findByText("Sign-up is closed")).toBeInTheDocument();
  });

  it("shows every problem at once and sends nothing", async () => {
    mockGetInfo.mockResolvedValue(INFO);
    render(<StartSchool />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    expect(screen.getByText("School name is required.")).toBeInTheDocument();
    expect(screen.getByText("Your name is required.")).toBeInTheDocument();
    expect(screen.getByText("Choose what the school teaches.")).toBeInTheDocument();
    expect(mockStart).not.toHaveBeenCalled();
  });

  it("sends the form, then opens the school with the emailed code", async () => {
    mockGetInfo.mockResolvedValue(INFO);
    mockStart.mockResolvedValue({ signup_id: "s-1", email: "ama@hilltop.test", minutes: 30 });
    mockVerify.mockResolvedValue({ access_token: "token" });
    mockStartSession.mockResolvedValue(true);
    render(<StartSchool />);

    await screen.findByLabelText("School name");
    fill("School name", "Hilltop Academy");
    await pick("start-country", "Ghana");
    await pick("start-level", "Basic school (KG to JHS)");
    fill("Your name", "Ama Mensah");
    fill("Email", "ama@hilltop.test");
    fill("Password", "Str0ng!Passw0rd");
    fill("Password again", "Str0ng!Passw0rd");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => expect(mockStart).toHaveBeenCalled());
    expect(mockStart.mock.calls[0][0]).toMatchObject({
      school_name: "Hilltop Academy",
      country: "gh",
      country_name: null,
      level: "basic",
      plan_id: "plan-1",
      form_token: "signed-token",
      website: "",
    });

    fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "4821" } });
    fireEvent.click(screen.getByRole("button", { name: "Open my school" }));
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/setup"));
    expect(mockVerify).toHaveBeenCalledWith("s-1", "4821");
    expect(mockStartSession).toHaveBeenCalledWith({ access_token: "token" });
  });

  it("sends the person back to the form when the sign-up has run out", async () => {
    mockGetInfo.mockResolvedValue(INFO);
    mockStart.mockResolvedValue({ signup_id: "s-1", email: "ama@hilltop.test", minutes: 30 });
    mockVerify.mockRejectedValue(new ApiError("This sign-up has run out of time. Fill in the form again.", 410));
    render(<StartSchool />);

    await screen.findByLabelText("School name");
    fill("School name", "Hilltop Academy");
    await pick("start-country", "Ghana");
    await pick("start-level", "Basic school (KG to JHS)");
    fill("Your name", "Ama Mensah");
    fill("Email", "ama@hilltop.test");
    fill("Password", "Str0ng!Passw0rd");
    fill("Password again", "Str0ng!Passw0rd");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "1111" } });
    fireEvent.click(screen.getByRole("button", { name: "Open my school" }));
    expect(await screen.findByText(/run out of time/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back to the form" }));
    expect(screen.getByLabelText("School name")).toHaveValue("Hilltop Academy");
  });
});

describe("Finish setting up", () => {
  it("takes the administrator to the wizard", () => {
    render(<SetupPrompt />);
    expect(screen.getByRole("link", { name: /Continue set-up/ })).toHaveAttribute("href", "/setup");
  });
});
