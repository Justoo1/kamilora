/**
 * The family portal against a mocked data layer: a child's tabs follow the
 * school's apps and the fee rule (primary guardian only, never the student),
 * an unknown child is "not found", the home page lists the children, and an
 * invitation is accepted into a session.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { ChildPage } from "@/components/portal/family/ChildPage";
import { FamilyHome } from "@/components/portal/family/FamilyHome";
import { FamilyAccount } from "@/components/portal/family/FamilyPages";
import { apiClient } from "@/lib/api-client";
import { WelcomePage } from "@/components/portal/family/WelcomePage";
import * as api from "@/lib/portal";
import type { Child, PortalMe } from "@/lib/portal";

const mockSearchParams = new URLSearchParams();
const replace = jest.fn();
let mockId = "s1";
const startSession = jest.fn();

jest.mock("@/lib/portal", () => ({
  ...jest.requireActual("@/lib/portal"),
  fetchPortalMe: jest.fn(),
  fetchOverview: jest.fn(),
  fetchChildFees: jest.fn(),
  fetchChildAttendance: jest.fn(),
  fetchChildExams: jest.fn(),
  fetchMyAnnouncements: jest.fn(),
  checkWelcome: jest.fn(),
  acceptWelcome: jest.fn(),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace, back: jest.fn() }),
  useParams: () => ({ id: mockId }),
  usePathname: () => "/portal",
  useSearchParams: () => mockSearchParams,
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "Africa/Accra" },
    formatDate: (iso: string) => `d:${iso}`,
    formatDateTime: (iso: string) => `dt:${iso}`,
  }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "unauthenticated" }, startSession }),
}));

const fetchPortalMe = api.fetchPortalMe as jest.Mock;

function child(overrides: Partial<Child>): Child {
  return {
    id: "s1",
    name: "Ama Mensah",
    first_name: "Ama",
    student_number: "STU00001",
    class_name: "Basic 3A",
    academic_year: "2026/27",
    is_primary: true,
    is_self: false,
    sees_fees: true,
    ...overrides,
  };
}

function me(overrides: Partial<PortalMe>): PortalMe {
  return {
    kind: "guardian",
    name: "Efua Mensah",
    school: "Sunrise School",
    children: [child({}), child({ id: "s2", name: "Kofi Mensah", first_name: "Kofi", is_primary: false, sees_fees: false })],
    sections: { attendance: true, reports: true, fees: true, timetable: true, exams: true },
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  mockId = "s1";
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  (api.fetchOverview as jest.Mock).mockResolvedValue({
    child: child({}),
    today: { date: "2026-12-17", status: "late", minutes_late: 10, closure: null },
    fees: { currency: "GHS", balance: 500, overdue: 200 },
    latest_report: null,
    next_closure: null,
    current_term: { name: "Term 1", start_date: "2026-09-08", end_date: "2026-12-18" },
    announcements: [],
  });
  (api.fetchMyAnnouncements as jest.Mock).mockResolvedValue({ items: [], total: 0, page: 1, size: 3, pages: 0 });
});

it("offers fees only to a child whose fees this account may see", async () => {
  fetchPortalMe.mockResolvedValue(me({}));
  render(<ChildPage />);
  expect(await screen.findByRole("tab", { name: "Fees" })).toBeInTheDocument();
  expect(await screen.findByText("Late (10 min)")).toBeInTheDocument();
  expect(screen.getByText(/200\.00 overdue/)).toBeInTheDocument();

  mockId = "s2";
  render(<ChildPage />);
  await screen.findByRole("heading", { name: "Kofi Mensah" });
  expect(screen.getAllByRole("tab", { name: "Fees" })).toHaveLength(1);
});

it("leaves out the sections whose app the school doesn't use, and ignores a tab in the URL it doesn't offer", async () => {
  fetchPortalMe.mockResolvedValue(me({ sections: { attendance: false, reports: true, fees: false, timetable: false, exams: false } }));
  mockSearchParams.set("tab", "fees");
  render(<ChildPage />);
  await screen.findByRole("heading", { name: "Ama Mensah" });
  expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual(["Overview", "Report cards"]);
  expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");
  expect(api.fetchChildFees).not.toHaveBeenCalled();
});

it("shows a child's own exam papers, latest timetable first", async () => {
  fetchPortalMe.mockResolvedValue(me({}));
  mockSearchParams.set("tab", "exams");
  (api.fetchChildExams as jest.Mock).mockResolvedValue([
    {
      id: "tt-1",
      name: "Mid-term tests",
      term: "Term 1, 2026/2027",
      start_date: "2026-10-19",
      end_date: "2026-10-23",
      sittings: [{ date: "2026-10-19", start_time: "09:00", end_time: "10:00", subject: "English", paper: null, room: null }],
    },
    {
      id: "tt-2",
      name: "End of term examinations",
      term: "Term 1, 2026/2027",
      start_date: "2026-12-07",
      end_date: "2026-12-11",
      sittings: [
        { date: "2026-12-07", start_time: "08:30", end_time: "10:00", subject: "Mathematics", paper: "Paper 1", room: "Hall" },
        { date: "2026-12-07", start_time: "11:00", end_time: "12:00", subject: "French", paper: null, room: "Room 6" },
      ],
    },
  ]);
  render(<ChildPage />);
  expect(await screen.findByText("Mathematics Paper 1")).toBeInTheDocument();
  expect(api.fetchChildExams).toHaveBeenCalledWith("s1");
  expect(screen.getByText("08:30–10:00")).toBeInTheDocument();
  expect(screen.getByText("Hall")).toBeInTheDocument();
  const names = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
  expect(names.indexOf("End of term examinations")).toBeLessThan(names.indexOf("Mid-term tests"));
});

it("says when no exam timetable is published for the child", async () => {
  fetchPortalMe.mockResolvedValue(me({}));
  mockSearchParams.set("tab", "exams");
  (api.fetchChildExams as jest.Mock).mockResolvedValue([]);
  render(<ChildPage />);
  expect(await screen.findByText("No exam timetable has been published for Ama yet.")).toBeInTheDocument();
});

it("says a child who isn't linked to this account is not found", async () => {
  fetchPortalMe.mockResolvedValue(me({}));
  mockId = "someone-else";
  render(<ChildPage />);
  expect(await screen.findByRole("link", { name: /Home/ })).toHaveAttribute("href", "/portal");
  expect(api.fetchOverview).not.toHaveBeenCalled();
});

it("lists the children on the home page and tells staff with none what to do", async () => {
  fetchPortalMe.mockResolvedValue(me({}));
  render(<FamilyHome />);
  expect(await screen.findByRole("link", { name: /Ama Mensah/ })).toHaveAttribute("href", "/portal/students/s1");
  expect(screen.getByRole("link", { name: /Kofi Mensah/ })).toHaveAttribute("href", "/portal/students/s2");
  expect(await screen.findByText("No announcements from the school yet.")).toBeInTheDocument();
});

it("tells a staff member with no children linked how to get them linked", async () => {
  fetchPortalMe.mockResolvedValue(me({ kind: "staff", children: [] }));
  render(<FamilyHome />);
  expect(await screen.findByText(/No children at Sunrise School are linked/)).toBeInTheDocument();
});

it("accepts an invitation: shows who it is for, checks the passwords match, then signs in", async () => {
  mockSearchParams.set("token", "a-long-enough-token");
  (api.checkWelcome as jest.Mock).mockResolvedValue({
    name: "Efua Mensah",
    email: "efua@example.com",
    school: "Sunrise School",
    kind: "guardian",
  });
  (api.acceptWelcome as jest.Mock).mockResolvedValue({ access_token: "tok" });
  startSession.mockResolvedValue(true);
  render(<WelcomePage />);
  expect(await screen.findByRole("heading", { name: "Welcome, Efua" })).toBeInTheDocument();
  expect(screen.getByText("efua@example.com")).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "Sunny-Day-2026!" } });
  fireEvent.change(screen.getByLabelText("Password again"), { target: { value: "Sunny-Day-2027!" } });
  fireEvent.click(screen.getByRole("button", { name: "Set password and sign in" }));
  expect(screen.getByText("The two passwords don't match.")).toBeInTheDocument();
  expect(api.acceptWelcome).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText("Password again"), { target: { value: "Sunny-Day-2026!" } });
  fireEvent.click(screen.getByRole("button", { name: "Set password and sign in" }));
  await waitFor(() =>
    expect(api.acceptWelcome).toHaveBeenCalledWith("a-long-enough-token", "Sunny-Day-2026!", "Sunny-Day-2026!"),
  );
  await waitFor(() => expect(startSession).toHaveBeenCalledWith({ access_token: "tok" }));
  expect(replace).toHaveBeenCalledWith("/portal");
});

it("says plainly when an invitation has expired", async () => {
  const { ApiError } = jest.requireActual("@/lib/api-client");
  mockSearchParams.set("token", "a-long-enough-token");
  (api.checkWelcome as jest.Mock).mockRejectedValue(
    new ApiError("This invitation has expired. Ask the school to send a new one.", 400),
  );
  render(<WelcomePage />);
  expect(await screen.findByText("This invitation has expired. Ask the school to send a new one.")).toBeInTheDocument();
  expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
});

it("says plainly when no school day has been marked yet", async () => {
  fetchPortalMe.mockResolvedValue(me({}));
  mockSearchParams.set("tab", "attendance");
  (api.fetchChildAttendance as jest.Mock).mockResolvedValue({
    academic_year: "2026/27",
    terms: [{ id: "t1", name: "Term 1", counts: { present: 0, absent: 0, late: 0, excused: 0 }, rate: null }],
    counts: { present: 0, absent: 0, late: 0, excused: 0 },
    rate: null,
    days: [],
  });
  render(<ChildPage />);
  expect(await screen.findByText("No school days have been marked yet.")).toBeInTheDocument();
  expect(screen.getByText("None this year.")).toBeInTheDocument();
});

it("leaves lessons out when the school takes one register a day", async () => {
  fetchPortalMe.mockResolvedValue(me({}));
  mockSearchParams.set("tab", "attendance");
  (api.fetchChildAttendance as jest.Mock).mockResolvedValue({
    academic_year: "2026/27",
    terms: [],
    counts: { present: 3, absent: 0, late: 0, excused: 0 },
    rate: 100,
    days: [],
  });
  render(<ChildPage />);
  expect(await screen.findByText("None this year.")).toBeInTheDocument();
  expect(screen.queryByText(/Lessons missed this term/)).not.toBeInTheDocument();
});

it("shows the lessons a child missed this term, per subject and by date", async () => {
  fetchPortalMe.mockResolvedValue(me({}));
  mockSearchParams.set("tab", "attendance");
  (api.fetchChildAttendance as jest.Mock).mockResolvedValue({
    academic_year: "2026/27",
    terms: [],
    counts: { present: 3, absent: 0, late: 0, excused: 0 },
    rate: 100,
    days: [],
    lessons_in_use: true,
    lessons_term: "Term 1",
    lesson_subjects: [
      { subject: "Mathematics", missed: 2, late: 1, excused: 0, marked: 14 },
      { subject: "English", missed: 0, late: 0, excused: 0, marked: 12 },
    ],
    missed_lessons: [
      {
        date: "2026-12-15",
        period: "Period 2",
        start_time: "08:40:00",
        subject: "Mathematics",
        status: "absent",
        minutes_late: null,
        reason: "Clinic visit",
      },
      {
        date: "2026-12-14",
        period: "Period 1",
        start_time: "08:00:00",
        subject: "Mathematics",
        status: "late",
        minutes_late: 5,
        reason: null,
      },
    ],
  });
  render(<ChildPage />);
  expect(await screen.findByText("Lessons missed this term · Term 1")).toBeInTheDocument();
  const bySubject = screen.getByRole("list", { name: "Lessons by subject" });
  expect(bySubject).toHaveTextContent("Mathematics2 of 14 missed · 1 late");
  expect(bySubject).toHaveTextContent("English0 of 12 missed");
  const notAttended = screen.getByRole("list", { name: "Lessons not attended" });
  expect(notAttended).toHaveTextContent("d:2026-12-15 · Mathematics · Period 2 (08:40)");
  expect(notAttended).toHaveTextContent("Absent");
  expect(notAttended).toHaveTextContent("Clinic visit");
  expect(notAttended).toHaveTextContent("Late (5 min)");
});

it("says when no lesson has been marked this term", async () => {
  fetchPortalMe.mockResolvedValue(me({}));
  mockSearchParams.set("tab", "attendance");
  (api.fetchChildAttendance as jest.Mock).mockResolvedValue({
    academic_year: "2026/27",
    terms: [],
    counts: { present: 0, absent: 0, late: 0, excused: 0 },
    rate: null,
    days: [],
    lessons_in_use: true,
    lessons_term: "Term 1",
    lesson_subjects: [],
    missed_lessons: [],
  });
  render(<ChildPage />);
  expect(await screen.findByText("No lessons have been marked this term yet.")).toBeInTheDocument();
});

it("shows a wrong current password under its own field", async () => {
  const { ApiError } = jest.requireActual("@/lib/api-client");
  fetchPortalMe.mockResolvedValue(me({}));
  const post = jest.spyOn(apiClient, "post").mockRejectedValue(
    new ApiError("Current password is incorrect.", 400, "bad_request", {
      fields: { current_password: "Current password is incorrect." },
    }),
  );
  render(<FamilyAccount />);
  fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "wrong" } });
  fireEvent.change(screen.getByLabelText("New password"), { target: { value: "Another-Walk-2026-x!" } });
  fireEvent.change(screen.getByLabelText("New password again"), { target: { value: "Another-Walk-2026-x!" } });
  fireEvent.click(screen.getByRole("button", { name: "Change password" }));
  const message = await screen.findByText("Current password is incorrect.");
  expect(screen.getByLabelText("Current password")).toHaveAttribute("aria-describedby", message.id);
  post.mockRestore();
});
