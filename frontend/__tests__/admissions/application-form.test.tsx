/**
 * Admissions → the application form (new and edit): every problem is listed
 * at once, the server's messages land under their inputs, a new application
 * is sent trimmed, and an edit sends only what changed.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ApplicationForm, NewApplicationPage } from "@/components/admissions/ApplicationForm";
import type { Application } from "@/lib/admissions";

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/admissions/applications/new"),
  useRouter: () => ({ push: mockPush, replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({}),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

let mockPermissions: string[] = ["read", "create", "update"];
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
      formatDate: (iso: string) => fmt.formatDate(iso, s),
      formatDateTime: (iso: string) => fmt.formatDateTime(iso, s),
    }),
  };
});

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
import { TOAST_EVENT } from "@/lib/toast";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;
const patch = apiClient.patch as jest.Mock;

const application: Application = {
  id: "app-1",
  reference: "ADM-2026-0001",
  status: "submitted",
  source: "office",
  child_name: "Kofi Owusu",
  date_of_birth: "2020-03-04",
  grade_level: { id: "gl-1", name: "Primary 1" },
  intake_label: null,
  guardian_name: "Ama Owusu",
  contact_email: "ama@example.org",
  contact_phone: "024 000 0000",
  document_count: 0,
  created_at: "2026-05-01T09:00:00Z",
  status_changed_at: null,
  academic_year: null,
  first_name: "Kofi",
  middle_name: null,
  last_name: "Owusu",
  gender: "male",
  previous_school: null,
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
  declared_by: null,
  declared_at: null,
  notes: null,
  decision_note: null,
  decided_by: null,
  decided_at: null,
  student: null,
  created_by: { id: "user-1", name: "Office Clerk" },
  updated_at: null,
  documents: [],
  missing_documents: [],
  possible_duplicates: [],
  next_steps: [],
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

const toasts: string[] = [];
const onToast = (event: Event) => toasts.push((event as CustomEvent<{ message: string }>).detail.message);

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "create", "update"];
  toasts.length = 0;
  window.addEventListener(TOAST_EVENT, onToast);
  get.mockImplementation((path: string) => {
    if (path === "/admissions/options") {
      return Promise.resolve({
        grade_levels: [
          { id: "gl-1", name: "Primary 1" },
          { id: "gl-2", name: "Primary 2" },
        ],
        academic_years: [],
        current_year_id: null,
      });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

afterEach(() => window.removeEventListener(TOAST_EVENT, onToast));

const saveButton = (name = "Save application") => screen.getByRole("button", { name });
const type = (label: string | RegExp, value: string, scope: HTMLElement = document.body) =>
  fireEvent.change(within(scope).getByLabelText(label), { target: { value } });
const guardian = (which: "First guardian" | "Second guardian") => screen.getByRole("group", { name: which });

async function chooseLevel(name: string) {
  fireEvent.click(screen.getByLabelText(/^Applying for/));
  fireEvent.mouseDown(await screen.findByText(name));
}

async function fillValid() {
  type(/^First name/, "  Kofi ");
  type("Middle name", "   ");
  type(/^Last name/, " Owusu  ");
  type(/^Date of birth/, "2020-03-04");
  await chooseLevel("Primary 2");
  type(/^Name/, " Ama Owusu ", guardian("First guardian"));
  type("Phone", " 024 000 0000 ", guardian("First guardian"));
}

describe("a new application", () => {
  it("needs the create right", () => {
    mockPermissions = ["read"];
    render(<NewApplicationPage />);
    expect(screen.getByText("Access denied")).toBeInTheDocument();
    expect(screen.queryByLabelText(/^First name/)).not.toBeInTheDocument();
  });

  it("keeps Save off until something is typed", () => {
    render(<NewApplicationPage />);
    expect(saveButton()).toBeDisabled();
    expect(saveButton()).toHaveAttribute("title", "Nothing has been entered yet");
    type("Middle name", "Yaw");
    expect(saveButton()).toBeEnabled();
    type("Middle name", "");
    expect(saveButton()).toBeDisabled();
  });

  it("reports every missing required field at once and sends nothing", () => {
    render(<NewApplicationPage />);
    type(/^First name/, "   ");
    type("Middle name", "Yaw");
    fireEvent.click(saveButton());

    for (const message of [
      "First name is required.",
      "Last name is required.",
      "Date of birth is required.",
      "Applying for is required.",
      "Name is required.",
      "Give a phone number or an email for the first guardian.",
    ]) {
      expect(screen.getByText(message)).toBeInTheDocument();
    }
    expect(post).not.toHaveBeenCalled();
  });

  it("gives every text box its column length", () => {
    render(<NewApplicationPage />);
    expect(screen.getByLabelText(/^First name/)).toHaveAttribute("maxlength", "100");
    expect(screen.getByLabelText("Previous school")).toHaveAttribute("maxlength", "200");
    expect(screen.getByLabelText("Medical notes")).toHaveAttribute("maxlength", "5000");
    const first = within(guardian("First guardian"));
    expect(first.getByLabelText(/^Name/)).toHaveAttribute("maxlength", "255");
    expect(first.getByLabelText("Phone")).toHaveAttribute("maxlength", "32");
    expect(first.getByLabelText("Email")).toHaveAttribute("maxlength", "254");
    expect(first.getByLabelText("Occupation")).toHaveAttribute("maxlength", "128");
    expect(screen.getByText("Only staff see these.")).toBeInTheDocument();
  });

  it("refuses a date of birth in the future or with a mistyped year", async () => {
    render(<NewApplicationPage />);
    await fillValid();
    expect(screen.getByLabelText(/^Date of birth/)).toHaveAttribute("max");

    type(/^Date of birth/, "2999-01-01");
    fireEvent.click(saveButton());
    expect(screen.getByText("Date of birth can't be in the future.")).toBeInTheDocument();

    type(/^Date of birth/, "1950-01-01");
    expect(screen.queryByText("Date of birth can't be in the future.")).not.toBeInTheDocument();
    fireEvent.click(saveButton());
    expect(screen.getByText("Date of birth is too long ago. Check the year.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it("checks the guardians: contact, formats, and the same person twice", async () => {
    render(<NewApplicationPage />);
    await fillValid();
    const first = guardian("First guardian");

    type("Phone", "", first);
    fireEvent.click(saveButton());
    expect(screen.getByText("Give a phone number or an email for the first guardian.")).toBeInTheDocument();

    // An email answers it too.
    type("Email", "not-an-email", first);
    expect(screen.queryByText("Give a phone number or an email for the first guardian.")).not.toBeInTheDocument();
    type("Phone", "12ab", first);
    fireEvent.click(saveButton());
    expect(within(first).getByText("Email is not an email address.")).toBeInTheDocument();
    expect(within(first).getByText("Phone is not a phone number.")).toBeInTheDocument();

    type("Phone", "+233 (0)24-000.0000", first);
    type("Email", "ama@example.org", first);
    fireEvent.click(screen.getByRole("button", { name: "Add a second guardian" }));
    expect(screen.queryByRole("button", { name: "Add a second guardian" })).not.toBeInTheDocument();
    const second = guardian("Second guardian");
    fireEvent.click(saveButton());
    expect(within(second).getByText("Name is required.")).toBeInTheDocument();

    type(/^Name/, "ama   OWUSU", second);
    fireEvent.click(saveButton());
    expect(within(second).getByText("The second guardian is the same person as the first.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Remove second guardian" }));
    expect(screen.queryByRole("group", { name: "Second guardian" })).not.toBeInTheDocument();
    expect(screen.queryByText("The second guardian is the same person as the first.")).not.toBeInTheDocument();
  });

  it("sends the trimmed application, says so and opens it", async () => {
    post.mockResolvedValue({ ...application, id: "app-9" });
    render(<NewApplicationPage />);
    await fillValid();
    type("Office notes", "  Came in on Monday. ");
    fireEvent.click(screen.getByRole("button", { name: "Add a second guardian" }));
    const second = guardian("Second guardian");
    type(/^Name/, "Yaw Owusu", second);
    fireEvent.click(within(second).getByLabelText("Relationship"));
    fireEvent.mouseDown(await screen.findByText("Father"));
    fireEvent.click(saveButton());

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/admissions/applications/app-9"));
    expect(post).toHaveBeenCalledWith("/admissions/applications", {
      grade_level_id: "gl-2",
      first_name: "Kofi",
      middle_name: null,
      last_name: "Owusu",
      gender: null,
      date_of_birth: "2020-03-04",
      previous_school: null,
      address: null,
      city: null,
      medical_notes: null,
      guardians: [
        { name: "Ama Owusu", relationship: "guardian", phone: "024 000 0000", email: null, address: null, occupation: null },
        { name: "Yaw Owusu", relationship: "father", phone: null, email: null, address: null, occupation: null },
      ],
      notes: "Came in on Monday.",
    });
    expect(toasts).toEqual(["Application saved"]);
  });

  it("puts the server's messages under their inputs and clears each on change", async () => {
    post.mockRejectedValue(
      new ApiError("Validation failed", 422, null, {
        fields: {
          "guardians.0.email": "Email is not an email address.",
          "guardians.1.name": "The second guardian is the same person as the first.",
          first_name: "First name must be 100 characters or fewer.",
        },
      }),
    );
    render(<NewApplicationPage />);
    await fillValid();
    type("Email", "ama@example.org", guardian("First guardian"));
    fireEvent.click(screen.getByRole("button", { name: "Add a second guardian" }));
    type(/^Name/, "Ama  Owusu Jr", guardian("Second guardian"));
    fireEvent.click(saveButton());

    const first = guardian("First guardian");
    const second = guardian("Second guardian");
    expect(await within(first).findByText("Email is not an email address.")).toBeInTheDocument();
    expect(within(second).getByText("The second guardian is the same person as the first.")).toBeInTheDocument();
    expect(screen.getByText("First name must be 100 characters or fewer.")).toBeInTheDocument();
    // Every message has an input: no banner repeats them.
    expect(screen.queryByText("Validation failed")).not.toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();

    type("Email", "ama.owusu@example.org", first);
    expect(within(first).queryByText("Email is not an email address.")).not.toBeInTheDocument();
    expect(within(second).getByText("The second guardian is the same person as the first.")).toBeInTheDocument();
    type(/^First name/, "Kofi");
    expect(screen.queryByText("First name must be 100 characters or fewer.")).not.toBeInTheDocument();
  });

  it("shows a refusal no input owns above the form", async () => {
    post.mockRejectedValue(new ApiError("Applications are closed for this year.", 409));
    render(<NewApplicationPage />);
    await fillValid();
    fireEvent.click(saveButton());
    expect(await screen.findByText("Applications are closed for this year.")).toBeInTheDocument();
  });

  it("asks before Cancel throws away what was typed", () => {
    render(<NewApplicationPage />);
    type(/^First name/, "Kofi");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("You have unsaved changes. Leave this page?")).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Leave" }));
    expect(mockPush).toHaveBeenCalledWith("/admissions/applications");
  });

  it("goes straight back to the list when nothing was typed", () => {
    render(<NewApplicationPage />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(mockPush).toHaveBeenCalledWith("/admissions/applications");
  });
});

describe("editing an application", () => {
  it("starts from the saved values with Save off", () => {
    render(<ApplicationForm application={application} />);
    expect(screen.getByLabelText(/^First name/)).toHaveValue("Kofi");
    expect(screen.getByLabelText(/^Applying for/)).toHaveTextContent("Primary 1");
    expect(within(guardian("First guardian")).getByLabelText("Relationship")).toHaveTextContent("Mother");
    expect(saveButton("Save changes")).toBeDisabled();
    expect(saveButton("Save changes")).toHaveAttribute("title", "Nothing has changed yet");
  });

  it("sends only the fields that changed", async () => {
    const saved = { ...application, city: "Kumasi" };
    patch.mockResolvedValue(saved);
    const onSaved = jest.fn();
    render(<ApplicationForm application={application} onSaved={onSaved} />);
    type("Town or city", " Kumasi ");
    // Typed and put back: not a change.
    type(/^Last name/, "Owusu ");
    fireEvent.click(saveButton("Save changes"));

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(saved));
    expect(patch).toHaveBeenCalledWith("/admissions/applications/app-1", { city: "Kumasi" });
    expect(toasts).toEqual(["Saved"]);
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("sends the guardians whole when one of their fields changed", async () => {
    patch.mockResolvedValue(application);
    const onSaved = jest.fn();
    render(<ApplicationForm application={application} onSaved={onSaved} />);
    type("Occupation", "", guardian("First guardian"));
    fireEvent.click(saveButton("Save changes"));

    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(patch).toHaveBeenCalledWith("/admissions/applications/app-1", {
      guardians: [
        {
          name: "Ama Owusu",
          relationship: "mother",
          phone: "024 000 0000",
          email: "ama@example.org",
          address: null,
          occupation: null,
        },
      ],
    });
  });

  it("checks an edit like a new application", () => {
    render(<ApplicationForm application={application} />);
    type(/^Last name/, "   ");
    type("Phone", "", guardian("First guardian"));
    type("Email", "", guardian("First guardian"));
    fireEvent.click(saveButton("Save changes"));
    expect(screen.getByText("Last name is required.")).toBeInTheDocument();
    expect(screen.getByText("Give a phone number or an email for the first guardian.")).toBeInTheDocument();
    expect(patch).not.toHaveBeenCalled();
  });

  it("asks before Cancel throws away a change", () => {
    const onClose = jest.fn();
    render(<ApplicationForm application={application} onClose={onClose} />);
    type("Town or city", "Kumasi");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Leave" }));
    expect(onClose).toHaveBeenCalled();
  });
});
