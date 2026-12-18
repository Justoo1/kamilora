/**
 * Admissions → one application: warnings, the steps the server offers and the
 * person may take, enrolling, editing, documents, deleting, and the read-only
 * state once it has become a student.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ApplicationPage } from "@/components/admissions/ApplicationPage";
import type { Application, ApplicationDocument, NextStep } from "@/lib/admissions";

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/admissions/applications/app-1"),
  useRouter: () => ({ push: mockPush, replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({ id: "app-1" }),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

const EVERYTHING = ["read", "create", "update", "delete", "decide", "enrol", "configure"];
let mockPermissions: string[] = EVERYTHING;
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "office@test.com",
        full_name: "Office Clerk",
        is_admin: false,
        groups: [{ app_name: "admissions", permissions: mockPermissions }],
      },
      accessToken: "token",
    },
  }),
}));

jest.mock("@/context/settings-context", () => {
  const fmt = jest.requireActual("@/lib/format");
  const s = fmt.DEFAULT_SETTINGS;
  return {
    useSettings: () => ({
      settings: s,
      defaultCurrency: "GHS",
      formatDate: (iso: string) => fmt.formatDate(iso, s),
      formatDateTime: (iso: string) => fmt.formatDateTime(iso, s),
    }),
  };
});

jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: ({ resModel, resId, title }: { resModel: string; resId: string; title: string }) => (
    <div data-testid="history">{`${title} ${resModel} ${resId}`}</div>
  ),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    put: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
    postForm: jest.fn(),
    getBlob: jest.fn(),
  },
}));

import { ApiError, apiClient } from "@/lib/api-client";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";
import { TOAST_EVENT } from "@/lib/toast";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;
const patch = apiClient.patch as jest.Mock;
const del = apiClient.delete as jest.Mock;
const postForm = apiClient.postForm as jest.Mock;
const getBlob = apiClient.getBlob as jest.Mock;

const step = (status: NextStep["status"], label: string, verb: NextStep["verb"], needs_note = false): NextStep => ({
  status,
  label,
  verb,
  needs_note,
  blocked: null,
});

const SUBMITTED_STEPS = [
  step("under_review", "Start review", "update"),
  step("offered", "Offer a place", "decide"),
  step("waitlisted", "Put on the waiting list", "decide"),
  step("declined", "Decline", "decide"),
  step("withdrawn", "Family withdrew", "update"),
];
const OFFERED_STEPS = [
  step("waitlisted", "Move to the waiting list", "decide", true),
  step("declined", "Take the offer back", "decide", true),
  step("withdrawn", "Family turned the place down", "update"),
];

const birthCertificate: ApplicationDocument = {
  id: "doc-1",
  doc_key: "birth_certificate",
  label: "Birth certificate",
  file_name: "kofi-birth-certificate.pdf",
  mime_type: "application/pdf",
  size_bytes: 204800,
  created_at: "2026-05-02T10:00:00Z",
};

const base: Application = {
  id: "app-1",
  reference: "ADM-2026-0001",
  status: "submitted",
  source: "online",
  child_name: "Kofi Owusu",
  date_of_birth: "2020-03-04",
  grade_level: { id: "gl-1", name: "Primary 1" },
  intake_label: "September 2026",
  guardian_name: "Ama Owusu",
  contact_email: "ama@example.org",
  contact_phone: "024 000 0000",
  document_count: 1,
  created_at: "2026-05-01T15:00:00Z",
  status_changed_at: null,
  academic_year: { id: "year-1", name: "2026/27" },
  first_name: "Kofi",
  middle_name: null,
  last_name: "Owusu",
  gender: "male",
  previous_school: "Little Stars Nursery",
  address: "1 School Road",
  city: "Accra",
  medical_notes: null,
  guardians: [
    {
      name: "Ama Owusu",
      relationship: "mother",
      phone: "024 000 0000",
      email: "ama@example.org",
      address: null,
      occupation: "Trader",
    },
  ],
  declared_by: "Ama Owusu",
  declared_at: "2026-05-01T15:00:00Z",
  notes: null,
  decision_note: null,
  decided_by: null,
  decided_at: null,
  student: null,
  created_by: null,
  updated_at: null,
  documents: [birthCertificate],
  missing_documents: [],
  possible_duplicates: [],
  next_steps: SUBMITTED_STEPS,
  editable: true,
  can_enrol: false,
  fee_state: "not_required",
  fee_amount: null,
  fee_paid_at: null,
  fee_waived_reason: null,
  fee_transaction_id: null,
  fee_reference: null,
  can_waive_fee: false,
};

const offered: Application = { ...base, status: "offered", next_steps: OFFERED_STEPS, can_enrol: true };

const classes = [
  { id: "c-1", name: "Primary 1A", academic_year: "2026/27", grade_level_id: "gl-1", places_left: 3 },
  { id: "c-2", name: "Primary 1B", academic_year: "2026/27", grade_level_id: "gl-1", places_left: 0 },
  { id: "c-3", name: "Primary 1C", academic_year: "2026/27", grade_level_id: "gl-1", places_left: null },
  { id: "c-4", name: "Primary 2A", academic_year: "2026/27", grade_level_id: "gl-2", places_left: 10 },
];

const admissionSettings = {
  is_open: true,
  intake_label: "September 2026",
  academic_year: { id: "year-1", name: "2026/27" },
  opens_on: null,
  closes_on: null,
  grade_levels: [],
  instructions: null,
  declaration: null,
  documents: [
    { key: "birth_certificate", label: "Birth certificate", required: true },
    { key: "last_report", label: "Last school report", required: false },
  ],
  notify_emails: [],
  accepting: true,
  not_accepting_reason: null,
  apply_url: null,
};

/** What the server holds: a save replaces it, and every reload reads it. */
let current: Application;
let missing = false;
const toasts: string[] = [];
const historyReloads: unknown[] = [];
const onToast = (event: Event) => toasts.push((event as CustomEvent<{ message: string }>).detail.message);
const onHistory = (event: Event) => historyReloads.push((event as CustomEvent).detail);

const stores = (next: Application) => () => {
  current = next;
  return Promise.resolve(next);
};

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = EVERYTHING;
  current = base;
  missing = false;
  toasts.length = 0;
  historyReloads.length = 0;
  window.addEventListener(TOAST_EVENT, onToast);
  window.addEventListener(SYNAPSE_CHATTER_EVENT, onHistory);
  get.mockImplementation((path: string) => {
    if (path === "/admissions/applications/app-1") {
      return missing ? Promise.reject(new ApiError("Not found", 404)) : Promise.resolve(current);
    }
    if (path === "/admissions/classes?academic_year_id=year-1") return Promise.resolve(classes);
    if (path === "/admissions/settings") return Promise.resolve(admissionSettings);
    if (path === "/admissions/options") {
      return Promise.resolve({ grade_levels: [{ id: "gl-1", name: "Primary 1" }], academic_years: [], current_year_id: null });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

afterEach(() => {
  window.removeEventListener(TOAST_EVENT, onToast);
  window.removeEventListener(SYNAPSE_CHATTER_EVENT, onHistory);
});

async function open(application: Application = base) {
  current = application;
  render(<ApplicationPage />);
  await screen.findByRole("heading", { name: `${application.child_name} · ${application.reference}` });
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const dialog = () => screen.getByRole("dialog");
const inDialog = () => within(dialog());

// ── Header, details, warnings ────────────────────────────────────────────────

describe("what the page shows", () => {
  it("names the child, the status in words, where it came from and when", async () => {
    await open();
    expect(screen.getByRole("link", { name: "Applications" })).toHaveAttribute("href", "/admissions/applications");
    expect(screen.getByText("Submitted")).toBeInTheDocument();
    expect(screen.queryByText("submitted")).not.toBeInTheDocument();
    expect(screen.getByText(/Online · Received 05\/01\/2026/)).toBeInTheDocument();
    expect(screen.getByText("Primary 1 (2026/27)")).toBeInTheDocument();
    expect(screen.getByText("Mother")).toBeInTheDocument();
    expect(screen.queryByText("mother")).not.toBeInTheDocument();
    expect(screen.getByText(/^Declared by Ama Owusu on 05\/01\/2026/)).toBeInTheDocument();
    expect(screen.getByTestId("history")).toHaveTextContent("History adm_applications app-1");
  });

  it("shows the decision and what the family was told", async () => {
    await open({
      ...base,
      status: "declined",
      source: "office",
      decided_by: { id: "user-2", name: "Head Teacher" },
      decided_at: "2026-05-10T15:00:00Z",
      decision_note: "The class is full this year.",
    });
    expect(screen.getByText(/^Entered by the office/)).toBeInTheDocument();
    expect(screen.getByText("Head Teacher")).toBeInTheDocument();
    expect(screen.queryByText("user-2")).not.toBeInTheDocument();
    expect(screen.getByText("Told to the family")).toBeInTheDocument();
    expect(screen.getByText("The class is full this year.")).toBeInTheDocument();
  });

  it("warns about documents still needed and possible duplicates", async () => {
    await open({
      ...base,
      missing_documents: ["Birth certificate", "Last school report"],
      possible_duplicates: [
        { kind: "application", id: "app-7", label: "ADM-2026-0007 Kofi Owusu", detail: "Primary 1, declined" },
        { kind: "student", id: "stu-3", label: "STU00003 Kofi Owusu", detail: "Primary 2B" },
      ],
    });
    expect(screen.getByText("Still needed: Birth certificate, Last school report")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ADM-2026-0007 Kofi Owusu" })).toHaveAttribute(
      "href",
      "/admissions/applications/app-7",
    );
    expect(screen.getByRole("link", { name: "STU00003 Kofi Owusu" })).toHaveAttribute("href", "/school/students/stu-3");
    expect(screen.getByText(/Primary 1, declined/)).toBeInTheDocument();
  });

  it("says the application is gone on a 404, with the way back", async () => {
    missing = true;
    render(<ApplicationPage />);
    await screen.findByRole("link", { name: "Back to Applications" });
    // The shared not-found panel, naming an application (its own spacing is not this page's to test).
    expect(document.body).toHaveTextContent(/This application ?doesn.t exist or was deleted\./);
    expect(screen.getByRole("link", { name: "Back to Applications" })).toHaveAttribute("href", "/admissions/applications");
    // A 404 is not tried again.
    expect(get.mock.calls.filter(([path]) => path === "/admissions/applications/app-1")).toHaveLength(1);
  });

  it("needs the read right", () => {
    mockPermissions = [];
    render(<ApplicationPage />);
    expect(screen.getByText("Access denied")).toBeInTheDocument();
    expect(get).not.toHaveBeenCalled();
  });
});

// ── Status ───────────────────────────────────────────────────────────────────

describe("status steps", () => {
  it("offers the server's steps, in its words", async () => {
    await open();
    const steps = within(screen.getByRole("group", { name: "Next step" }));
    for (const s of SUBMITTED_STEPS) expect(steps.getByRole("button", { name: s.label })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enrol" })).not.toBeInTheDocument();
  });

  it("leaves out the steps the person has no right to", async () => {
    mockPermissions = ["read", "update"];
    await open();
    expect(button("Start review")).toBeInTheDocument();
    expect(button("Family withdrew")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Offer a place" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Decline" })).not.toBeInTheDocument();
  });

  it("shows no steps at all to someone who can take none", async () => {
    mockPermissions = ["read"];
    await open();
    expect(screen.queryByRole("group", { name: "Next step" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("asks a short question for a plain step, then changes the status", async () => {
    const next: Application = { ...base, status: "under_review", next_steps: [] };
    post.mockImplementation(stores(next));
    await open();
    fireEvent.click(button("Start review"));
    expect(inDialog().getByText("Start review of this application?")).toBeInTheDocument();
    expect(inDialog().queryByRole("textbox")).not.toBeInTheDocument();
    fireEvent.click(inDialog().getByRole("button", { name: "Start review" }));

    expect(await screen.findByText("Under review")).toBeInTheDocument();
    expect(post).toHaveBeenCalledWith("/admissions/applications/app-1/status", { status: "under_review", note: null });
    expect(toasts).toEqual(["Status changed"]);
    expect(historyReloads).toEqual([{ res_model: "adm_applications", res_id: "app-1" }]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Next step" })).not.toBeInTheDocument();
  });

  it("offers a message to the family with a decision, and does not insist on one", async () => {
    post.mockImplementation(stores({ ...base, status: "offered", next_steps: OFFERED_STEPS, can_enrol: true }));
    await open();
    fireEvent.click(button("Offer a place"));
    const message = inDialog().getByLabelText("Message to the family");
    expect(message).toHaveAttribute("maxlength", "1000");
    expect(
      inDialog().getByText("The family is emailed this message if applicant emails are switched on."),
    ).toBeInTheDocument();
    fireEvent.change(message, { target: { value: "  Welcome to the school.  " } });
    fireEvent.click(inDialog().getByRole("button", { name: "Offer a place" }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/admissions/applications/app-1/status", {
        status: "offered",
        note: "Welcome to the school.",
      }),
    );
    expect(await screen.findByText("Offered")).toBeInTheDocument();
  });

  it("refuses an empty reason where one is needed, then sends it", async () => {
    post.mockImplementation(stores({ ...base, status: "declined", next_steps: [] }));
    await open(offered);
    fireEvent.click(button("Take the offer back"));
    const reason = inDialog().getByLabelText(/^Reason/);
    fireEvent.change(reason, { target: { value: "   " } });
    fireEvent.click(inDialog().getByRole("button", { name: "Take the offer back" }));
    expect(inDialog().getByText("A reason is required.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    fireEvent.change(reason, { target: { value: "The fees were not paid." } });
    expect(inDialog().queryByText("A reason is required.")).not.toBeInTheDocument();
    fireEvent.click(inDialog().getByRole("button", { name: "Take the offer back" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/admissions/applications/app-1/status", {
        status: "declined",
        note: "The fees were not paid.",
      }),
    );
  });

  it("shows the server's refusal inside the dialog and starts clean when reopened", async () => {
    post.mockRejectedValue(new ApiError("It is already declined.", 409));
    await open(offered);
    fireEvent.click(button("Take the offer back"));
    fireEvent.change(inDialog().getByLabelText(/^Reason/), { target: { value: "Changed our mind" } });
    fireEvent.click(inDialog().getByRole("button", { name: "Take the offer back" }));
    expect(await inDialog().findByText("It is already declined.")).toBeInTheDocument();
    expect(toasts).toEqual([]);

    fireEvent.click(inDialog().getByRole("button", { name: "Cancel" }));
    fireEvent.click(button("Take the offer back"));
    expect(inDialog().getByLabelText(/^Reason/)).toHaveValue("");
    expect(inDialog().queryByText("It is already declined.")).not.toBeInTheDocument();
  });
});

// ── Enrol ────────────────────────────────────────────────────────────────────

describe("enrolling", () => {
  it("is offered only when the application can be enrolled", async () => {
    await open(base);
    expect(screen.queryByRole("button", { name: "Enrol" })).not.toBeInTheDocument();
  });

  it("is off, with the reason, for someone who is not an admissions manager", async () => {
    mockPermissions = ["read", "update", "decide"];
    await open(offered);
    expect(button("Enrol")).toBeDisabled();
    expect(button("Enrol")).toHaveAttribute("title", "Only an admissions manager can enrol.");
  });

  it("lists the classes of the application's grade level and refuses a full one", async () => {
    await open(offered);
    fireEvent.click(button("Enrol"));
    expect(screen.getByRole("heading", { name: "Enrol Kofi Owusu" })).toBeInTheDocument();
    expect(inDialog().getByText(/A student record is created in School with the next student number/)).toBeInTheDocument();
    expect(inDialog().getByText("Left empty, today is used.")).toBeInTheDocument();
    expect(inDialog().getByText("Left empty, the next number is used.")).toBeInTheDocument();
    expect(inDialog().getByLabelText("Student number")).toHaveAttribute("maxlength", "32");

    await inDialog().findByText(/^Only Primary 1 classes are listed/);
    fireEvent.click(inDialog().getByLabelText("Class"));
    expect(inDialog().getByText("Primary 1A (2026/27), 3 places left")).toBeInTheDocument();
    expect(inDialog().getByText("Primary 1B (2026/27), full")).toBeInTheDocument();
    expect(inDialog().getByText("Primary 1C (2026/27)")).toBeInTheDocument();
    expect(inDialog().queryByText(/Primary 2A/)).not.toBeInTheDocument();
    expect(inDialog().getAllByText("No class yet").length).toBeGreaterThan(0);

    fireEvent.mouseDown(inDialog().getByText("Primary 1B (2026/27), full"));
    expect(inDialog().getByText("Primary 1B is full.")).toBeInTheDocument();
    fireEvent.click(inDialog().getByRole("button", { name: "Enrol" }));
    expect(post).not.toHaveBeenCalled();
  });

  it("checks the admission date and the student number", async () => {
    await open(offered);
    fireEvent.click(button("Enrol"));
    fireEvent.change(inDialog().getByLabelText("Admission date"), { target: { value: "2020-03-04" } });
    fireEvent.change(inDialog().getByLabelText("Student number"), { target: { value: "STU 12/3" } });
    fireEvent.click(inDialog().getByRole("button", { name: "Enrol" }));
    expect(inDialog().getByText("Admission date must be after Date of birth.")).toBeInTheDocument();
    expect(
      inDialog().getByText("Student number can only contain letters, digits, underscores and hyphens."),
    ).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it("says so when the grade level has no class", async () => {
    await open({ ...offered, grade_level: { id: "gl-9", name: "Primary 6" } });
    fireEvent.click(button("Enrol"));
    expect(
      await inDialog().findByText("There is no Primary 6 class yet. A class can be chosen later in School."),
    ).toBeInTheDocument();
    expect(inDialog().getByLabelText("Class")).toBeDisabled();
  });

  it("sends what was chosen and shows what was done", async () => {
    const enrolled: Application = {
      ...offered,
      status: "enrolled",
      next_steps: [],
      can_enrol: false,
      editable: false,
      documents: [],
      student: { id: "stu-12", name: "STU00012 Kofi Owusu" },
    };
    post.mockImplementation(() => {
      current = enrolled;
      return Promise.resolve({
        application: enrolled,
        student: { id: "stu-12", name: "Kofi Owusu" },
        student_number: "STU00012",
        class_name: "Primary 1A",
        guardians: ["Ama Owusu (new contact)", "Yaw Owusu could not be added: Email is not an email address."],
        documents_moved: 1,
      });
    });
    await open(offered);
    fireEvent.click(button("Enrol"));
    await inDialog().findByText(/^Only Primary 1 classes are listed/);
    fireEvent.click(inDialog().getByLabelText("Class"));
    fireEvent.mouseDown(inDialog().getByText("Primary 1A (2026/27), 3 places left"));
    fireEvent.change(inDialog().getByLabelText("Admission date"), { target: { value: "2026-09-01" } });
    fireEvent.change(inDialog().getByLabelText("Student number"), { target: { value: " STU00012 " } });
    fireEvent.click(inDialog().getByRole("button", { name: "Enrol" }));

    expect(await screen.findByRole("heading", { name: "Enrolled" })).toBeInTheDocument();
    expect(post).toHaveBeenCalledWith("/admissions/applications/app-1/enrol", {
      class_id: "c-1",
      admission_date: "2026-09-01",
      student_number: "STU00012",
    });
    expect(inDialog().getByText("STU00012")).toBeInTheDocument();
    expect(inDialog().getByText("Primary 1A")).toBeInTheDocument();
    expect(inDialog().getByText("Ama Owusu (new contact)")).toBeInTheDocument();
    expect(inDialog().getByRole("alert")).toHaveTextContent("Yaw Owusu could not be added");
    expect(inDialog().getByText("1 document moved")).toBeInTheDocument();
    expect(inDialog().getByRole("link", { name: "Open the student" })).toHaveAttribute("href", "/school/students/stu-12");
    expect(historyReloads).toEqual([{ res_model: "adm_applications", res_id: "app-1" }]);

    // Behind the result, the page is the enrolled application.
    fireEvent.click(inDialog().getByRole("button", { name: "Done" }));
    expect(screen.getByRole("link", { name: "STU00012 Kofi Owusu" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enrol" })).not.toBeInTheDocument();
  });

  it("enrols with nothing chosen", async () => {
    post.mockRejectedValue(new ApiError("stop", 409));
    await open(offered);
    fireEvent.click(button("Enrol"));
    fireEvent.click(inDialog().getByRole("button", { name: "Enrol" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/admissions/applications/app-1/enrol", {
        class_id: null,
        admission_date: null,
        student_number: null,
      }),
    );
  });

  it("puts the server's messages under their fields", async () => {
    post.mockRejectedValue(
      new ApiError("Validation failed", 422, null, {
        fields: { student_number: "Student number STU00012 is already used by Esi Mensah." },
      }),
    );
    await open(offered);
    fireEvent.click(button("Enrol"));
    fireEvent.change(inDialog().getByLabelText("Student number"), { target: { value: "STU00012" } });
    fireEvent.click(inDialog().getByRole("button", { name: "Enrol" }));
    expect(await inDialog().findByText("Student number STU00012 is already used by Esi Mensah.")).toBeInTheDocument();
    expect(inDialog().queryByText("Validation failed")).not.toBeInTheDocument();
    fireEvent.change(inDialog().getByLabelText("Student number"), { target: { value: "STU00013" } });
    expect(inDialog().queryByText("Student number STU00012 is already used by Esi Mensah.")).not.toBeInTheDocument();
  });
});

// ── Edit ─────────────────────────────────────────────────────────────────────

describe("editing", () => {
  it("switches to the form, saves only what changed and goes back to reading", async () => {
    patch.mockImplementation(stores({ ...base, city: "Kumasi" }));
    await open();
    expect(screen.queryByLabelText("Town or city")).not.toBeInTheDocument();
    fireEvent.click(button("Edit"));
    // The other actions wait until the edit is saved or cancelled.
    expect(screen.queryByRole("group", { name: "Next step" })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Town or city"), { target: { value: "Kumasi" } });
    fireEvent.click(button("Save changes"));

    expect(await screen.findByText("Kumasi")).toBeInTheDocument();
    expect(patch).toHaveBeenCalledWith("/admissions/applications/app-1", { city: "Kumasi" });
    expect(toasts).toEqual(["Saved"]);
    expect(historyReloads).toEqual([{ res_model: "adm_applications", res_id: "app-1" }]);
    expect(screen.queryByLabelText("Town or city")).not.toBeInTheDocument();
    expect(button("Edit")).toBeInTheDocument();
  });

  it("goes back to reading on Cancel", async () => {
    await open();
    fireEvent.click(button("Edit"));
    fireEvent.click(button("Cancel"));
    expect(screen.queryByLabelText("Town or city")).not.toBeInTheDocument();
    expect(patch).not.toHaveBeenCalled();
  });
});

// ── Documents ────────────────────────────────────────────────────────────────

describe("documents", () => {
  const pdf = (name = "report.pdf", bytes = 1000) => {
    const file = new File(["x"], name, { type: "application/pdf" });
    Object.defineProperty(file, "size", { value: bytes });
    return file;
  };
  const chooseFile = (file: File) =>
    fireEvent.change(inDialog().getByLabelText(/^File/), { target: { files: [file] } });

  it("lists them, or says there are none", async () => {
    await open();
    expect(screen.getByRole("heading", { name: "Documents (1)" })).toBeInTheDocument();
    const row = within(screen.getByRole("row", { name: /Birth certificate/ }));
    expect(row.getByText("kofi-birth-certificate.pdf")).toHaveAttribute("title", "kofi-birth-certificate.pdf");
    expect(row.getByText("200 KB")).toBeInTheDocument();
    expect(row.getByText("05/02/2026")).toBeInTheDocument();
  });

  it("says so when there are none", async () => {
    await open({ ...base, documents: [] });
    expect(screen.getByText("No documents yet.")).toBeInTheDocument();
  });

  it("downloads a document under its own file name", async () => {
    const createObjectURL = jest.fn(() => "blob:doc");
    const revokeObjectURL = jest.fn();
    Object.assign(URL, { createObjectURL, revokeObjectURL });
    const saved: string[] = [];
    const click = jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      saved.push(this.download);
    });
    const blob = new Blob(["pdf"]);
    getBlob.mockResolvedValue(blob);
    await open();
    fireEvent.click(button("Download kofi-birth-certificate.pdf"));

    await waitFor(() => expect(saved).toEqual(["kofi-birth-certificate.pdf"]));
    expect(getBlob).toHaveBeenCalledWith("/admissions/applications/app-1/documents/doc-1/download");
    expect(createObjectURL).toHaveBeenCalledWith(blob);
    click.mockRestore();
  });

  it("says why a download failed", async () => {
    getBlob.mockRejectedValue(new ApiError("The stored file could not be found. Ask an administrator to restore it.", 409));
    await open();
    fireEvent.click(button("Download kofi-birth-certificate.pdf"));
    expect(
      await screen.findByText("The stored file could not be found. Ask an administrator to restore it."),
    ).toBeInTheDocument();
  });

  it("removes a document after asking", async () => {
    del.mockImplementation(stores({ ...base, documents: [], document_count: 0 }));
    await open();
    fireEvent.click(button("Remove kofi-birth-certificate.pdf"));
    expect(inDialog().getByText(/The file is deleted for good/)).toBeInTheDocument();
    expect(del).not.toHaveBeenCalled();
    fireEvent.click(inDialog().getByRole("button", { name: "Remove" }));

    expect(await screen.findByText("No documents yet.")).toBeInTheDocument();
    expect(del).toHaveBeenCalledWith("/admissions/applications/app-1/documents/doc-1");
    expect(toasts).toEqual(["Document removed"]);
    expect(historyReloads).toEqual([{ res_model: "adm_applications", res_id: "app-1" }]);
  });

  it("adds one of the documents the form asks for", async () => {
    const second = { ...birthCertificate, id: "doc-2", doc_key: "last_report", label: "Last school report", file_name: "report.pdf" };
    postForm.mockImplementation(stores({ ...base, documents: [birthCertificate, second] }));
    await open();
    fireEvent.click(button("Add a document"));
    await inDialog().findByRole("option", { name: "Last school report" });
    expect(inDialog().getByLabelText(/^File/)).toHaveAttribute("accept", "image/jpeg,image/png,application/pdf");

    // Nothing chosen: both problems at once.
    fireEvent.click(inDialog().getByRole("button", { name: "Add document" }));
    expect(inDialog().getByText("Choose what this document is.")).toBeInTheDocument();
    expect(inDialog().getByText("Choose a file.")).toBeInTheDocument();
    expect(postForm).not.toHaveBeenCalled();

    fireEvent.change(inDialog().getByLabelText(/^Document/), { target: { value: "last_report" } });
    expect(inDialog().queryByLabelText(/^What is it/)).not.toBeInTheDocument();
    const file = pdf();
    chooseFile(file);
    fireEvent.click(inDialog().getByRole("button", { name: "Add document" }));

    expect(await screen.findByRole("heading", { name: "Documents (2)" })).toBeInTheDocument();
    const [path, form] = postForm.mock.calls[0] as [string, FormData];
    expect(path).toBe("/admissions/applications/app-1/documents");
    expect(form.get("file")).toBe(file);
    expect(form.get("doc_key")).toBe("last_report");
    expect(form.get("label")).toBeNull();
    expect(toasts).toEqual(["Document added"]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("needs to be told what 'Something else' is", async () => {
    postForm.mockImplementation(stores(base));
    await open();
    fireEvent.click(button("Add a document"));
    await inDialog().findByRole("option", { name: "Last school report" });
    fireEvent.change(inDialog().getByLabelText(/^Document/), { target: { value: "__other__" } });
    const what = inDialog().getByLabelText(/^What is it/);
    expect(what).toHaveAttribute("maxlength", "120");
    chooseFile(pdf("passport.pdf"));
    fireEvent.change(what, { target: { value: "   " } });
    fireEvent.click(inDialog().getByRole("button", { name: "Add document" }));
    expect(inDialog().getByText("Say what this document is.")).toBeInTheDocument();
    expect(postForm).not.toHaveBeenCalled();

    fireEvent.change(what, { target: { value: " Passport photo " } });
    fireEvent.click(inDialog().getByRole("button", { name: "Add document" }));
    await waitFor(() => expect(postForm).toHaveBeenCalled());
    const form = postForm.mock.calls[0][1] as FormData;
    expect(form.get("label")).toBe("Passport photo");
    expect(form.get("doc_key")).toBeNull();
  });

  it("refuses a file that is too large or of the wrong kind before sending", async () => {
    await open();
    fireEvent.click(button("Add a document"));
    await inDialog().findByRole("option", { name: "Last school report" });
    fireEvent.change(inDialog().getByLabelText(/^Document/), { target: { value: "last_report" } });

    chooseFile(pdf("scan.pdf", 6 * 1024 * 1024));
    expect(inDialog().getByText("scan.pdf is larger than 5 MB.")).toBeInTheDocument();
    fireEvent.click(inDialog().getByRole("button", { name: "Add document" }));
    expect(postForm).not.toHaveBeenCalled();

    chooseFile(new File(["x"], "report.docx", { type: "application/msword" }));
    expect(inDialog().queryByText("scan.pdf is larger than 5 MB.")).not.toBeInTheDocument();
    expect(inDialog().getByText("Choose a JPEG or PNG picture, or a PDF.")).toBeInTheDocument();
    fireEvent.click(inDialog().getByRole("button", { name: "Add document" }));
    expect(postForm).not.toHaveBeenCalled();
  });

  it("puts the server's messages under the right control", async () => {
    postForm.mockRejectedValue(
      new ApiError("Validation failed", 422, null, { fields: { file: "The file is not a real PDF." } }),
    );
    await open();
    fireEvent.click(button("Add a document"));
    await inDialog().findByRole("option", { name: "Last school report" });
    fireEvent.change(inDialog().getByLabelText(/^Document/), { target: { value: "last_report" } });
    chooseFile(pdf());
    fireEvent.click(inDialog().getByRole("button", { name: "Add document" }));
    expect(await inDialog().findByText("The file is not a real PDF.")).toBeInTheDocument();
    expect(inDialog().queryByText("Validation failed")).not.toBeInTheDocument();
  });

  it("stops at twelve documents and says why", async () => {
    const documents = Array.from({ length: 12 }, (_, i) => ({ ...birthCertificate, id: `doc-${i}`, file_name: `file-${i}.pdf` }));
    await open({ ...base, documents });
    expect(button("Add a document")).toBeDisabled();
    expect(button("Add a document")).toHaveAttribute(
      "title",
      "An application can hold up to 12 documents. Remove one first.",
    );
  });

  it("only lets someone with the update right add or remove", async () => {
    mockPermissions = ["read"];
    await open();
    expect(screen.queryByRole("button", { name: "Add a document" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Remove/ })).not.toBeInTheDocument();
    expect(button("Download kofi-birth-certificate.pdf")).toBeInTheDocument();
  });
});

// ── Enrolled, delete ─────────────────────────────────────────────────────────

describe("an enrolled application", () => {
  const enrolled: Application = {
    ...base,
    status: "enrolled",
    next_steps: [],
    editable: false,
    can_enrol: false,
    student: { id: "stu-12", name: "STU00012 Kofi Owusu" },
  };

  it("links to the student and can only be read", async () => {
    await open(enrolled);
    expect(screen.getByText(/This application became student/)).toHaveTextContent(
      "This application became student STU00012 Kofi Owusu. The record is now read-only here.",
    );
    expect(screen.getByRole("link", { name: "STU00012 Kofi Owusu" })).toHaveAttribute("href", "/school/students/stu-12");
    expect(screen.getByText("Enrolled")).toBeInTheDocument();
    expect(button("Edit")).toBeDisabled();
    expect(button("Edit")).toHaveAttribute(
      "title",
      "This application has become a student, so it can no longer be changed here.",
    );
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enrol" })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Next step" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add a document" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Remove/ })).not.toBeInTheDocument();
  });
});

describe("deleting", () => {
  it("asks first, then deletes and goes to the list", async () => {
    del.mockResolvedValue(undefined);
    await open();
    fireEvent.click(button("Delete"));
    expect(inDialog().getByText(/The application and its documents are removed for good/)).toBeInTheDocument();
    expect(del).not.toHaveBeenCalled();
    fireEvent.click(inDialog().getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/admissions/applications"));
    expect(del).toHaveBeenCalledWith("/admissions/applications/app-1");
    expect(toasts).toEqual(["Application deleted"]);
    // The deleted record is not read again.
    expect(get.mock.calls.filter(([path]) => path === "/admissions/applications/app-1")).toHaveLength(1);
  });

  it("shows the server's refusal in the dialog", async () => {
    del.mockRejectedValue(new ApiError("An offered application can't be deleted. Take the offer back first.", 409));
    await open();
    fireEvent.click(button("Delete"));
    fireEvent.click(inDialog().getByRole("button", { name: "Delete" }));
    expect(
      await inDialog().findByText("An offered application can't be deleted. Take the offer back first."),
    ).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("is not offered without the delete right", async () => {
    mockPermissions = ["read", "update"];
    await open();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });
});

// ── The application fee (Phase 10) ───────────────────────────────────────────

describe("the application fee", () => {
  const BLOCKED = "The application fee hasn't been paid. Wait for it, or waive it.";
  const unpaid: Application = {
    ...base,
    fee_state: "unpaid",
    fee_amount: 150,
    can_waive_fee: true,
    next_steps: SUBMITTED_STEPS.map((s) =>
      ["under_review", "offered", "waitlisted"].includes(s.status) ? { ...s, blocked: BLOCKED } : s,
    ),
  };

  it("says nothing about a fee when none is asked", async () => {
    await open();
    expect(screen.queryByRole("region", { name: "Application fee" })).not.toBeInTheDocument();
  });

  it("shows an unpaid fee, and keeps the review steps off with the reason", async () => {
    await open(unpaid);
    const panel = screen.getByRole("region", { name: "Application fee" });
    expect(panel).toHaveTextContent("Application fee GHS 150.00: Unpaid. The family can pay it from their status page.");
    expect(button("Start review")).toBeDisabled();
    expect(button("Start review")).toHaveAttribute("title", BLOCKED);
    expect(button("Offer a place")).toBeDisabled();
    expect(button("Decline")).toBeEnabled();
    expect(button("Family withdrew")).toBeEnabled();
    expect(screen.getByText(BLOCKED)).toBeInTheDocument();
  });

  it("waives the fee with a reason, which is required", async () => {
    const waived: Application = {
      ...unpaid,
      fee_state: "waived",
      fee_waived_reason: "Sibling already at the school",
      can_waive_fee: false,
      next_steps: SUBMITTED_STEPS,
    };
    post.mockImplementation(stores(waived));
    await open(unpaid);
    fireEvent.click(button("Waive fee"));
    expect(inDialog().getByText(/Kofi Owusu's family won't be asked to pay the GHS 150.00 fee\./)).toBeInTheDocument();
    fireEvent.click(inDialog().getByRole("button", { name: "Waive fee" }));
    expect(await inDialog().findByText("Reason is required.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    fireEvent.change(inDialog().getByRole("textbox"), { target: { value: "  Sibling already at the school " } });
    expect(inDialog().queryByText("Reason is required.")).not.toBeInTheDocument();
    fireEvent.click(inDialog().getByRole("button", { name: "Waive fee" }));

    await waitFor(() => expect(toasts).toContain("Fee waived"));
    expect(post).toHaveBeenCalledWith("/admissions/applications/app-1/waive-fee", {
      reason: "Sibling already at the school",
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Application fee" })).toHaveTextContent(
      "Application fee GHS 150.00: Waived: Sibling already at the school",
    );
    expect(button("Start review")).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Waive fee" })).not.toBeInTheDocument();
  });

  it("offers waiving only to someone who may decide", async () => {
    mockPermissions = ["read", "update"];
    await open(unpaid);
    expect(screen.getByRole("region", { name: "Application fee" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Waive fee" })).not.toBeInTheDocument();
  });

  it("shows a paid fee with its online payment's reference", async () => {
    await open({
      ...base,
      fee_state: "paid",
      fee_amount: 150,
      fee_paid_at: "2026-05-02T09:30:00Z",
      fee_reference: "OP-2026-00012",
      fee_transaction_id: "txn-1",
    });
    const panel = screen.getByRole("region", { name: "Application fee" });
    expect(panel).toHaveTextContent(/Application fee GHS 150\.00: Paid on .+ \(online payment OP-2026-00012\)/);
    // No Fees access here, so the reference is not a link.
    expect(within(panel).queryByRole("link")).not.toBeInTheDocument();
  });
});
