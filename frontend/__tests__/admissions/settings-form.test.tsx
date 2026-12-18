/**
 * Admissions → Application form: the saved state is shown, every client-side
 * problem lands under its own input, the body keeps a saved document's key,
 * the API's messages land under their fields, and someone without
 * `configure` can only read.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { SettingsForm } from "@/components/admissions/SettingsForm";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/admissions/settings"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

let permissions = ["read", "configure"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "registrar@test.com",
        full_name: "Registrar",
        is_admin: false,
        groups: [{ app_name: "admissions", permissions }],
      },
      accessToken: "token",
    },
  }),
}));

jest.mock("@/context/settings-context", () => {
  const fmt = jest.requireActual("@/lib/format");
  const s = fmt.DEFAULT_SETTINGS;
  return { useSettings: () => ({ settings: s, formatDate: (iso: string) => fmt.formatDate(iso, s) }) };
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
  },
}));

import { ApiError, apiClient } from "@/lib/api-client";
import { TOAST_EVENT } from "@/lib/toast";

const get = apiClient.get as jest.Mock;
const put = apiClient.put as jest.Mock;

const settings = {
  is_open: true,
  intake_label: "2027/28 academic year",
  academic_year: { id: "year-27", name: "2027/28" },
  opens_on: "2027-01-10",
  closes_on: "2027-03-31",
  grade_levels: [{ id: "g1", name: "Grade 1" }],
  instructions: "Bring the originals to the interview.",
  declaration: null,
  documents: [
    { key: "birth_certificate", label: "Birth certificate", required: true },
    { key: "last_report", label: "Last school report", required: false },
  ],
  notify_emails: ["admissions@hilltop.example"],
  accepting: false,
  not_accepting_reason: "Applications open on 10 January 2027.",
  apply_url: "https://hilltop.example/apply",
  application_fee: null,
  fee_income_account: null,
  fee_before_review: false,
  online_payments_ready: false,
};

const options = {
  grade_levels: [
    { id: "g1", name: "Grade 1" },
    { id: "g2", name: "Grade 2" },
  ],
  academic_years: [
    { id: "year-26", name: "2026/27" },
    { id: "year-27", name: "2027/28" },
  ],
  current_year_id: "year-26",
  income_accounts: [{ id: "acc-4180", name: "4180 Application fees" }],
};

/** The body an untouched form would send. */
const untouched = {
  is_open: true,
  intake_label: "2027/28 academic year",
  academic_year_id: "year-27",
  opens_on: "2027-01-10",
  closes_on: "2027-03-31",
  grade_level_ids: ["g1"],
  instructions: "Bring the originals to the interview.",
  declaration: null,
  documents: [
    { key: "birth_certificate", label: "Birth certificate", required: true },
    { key: "last_report", label: "Last school report", required: false },
  ],
  notify_emails: ["admissions@hilltop.example"],
  application_fee: null,
  fee_income_account_id: null,
  fee_before_review: false,
};

const saveButton = () => screen.getByRole("button", { name: "Save" });
const save = () => fireEvent.click(saveButton());
const type = (label: string | RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

function serve(saved: object = settings, opts: object = options) {
  get.mockImplementation((path: string) => {
    if (path === "/admissions/settings") return Promise.resolve(saved);
    if (path === "/admissions/options") return Promise.resolve(opts);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  permissions = ["read", "configure"];
  serve();
});

async function open() {
  render(<SettingsForm />);
  await screen.findByLabelText("Intake");
}

it("loads the saved settings", async () => {
  await open();
  expect(screen.getByRole("heading", { name: "Application form" })).toBeInTheDocument();
  expect(screen.getByLabelText("Take applications")).toBeChecked();
  expect(screen.getByLabelText("Intake")).toHaveValue("2027/28 academic year");
  expect(screen.getByLabelText("Intake")).toHaveAttribute("maxLength", "100");
  expect(screen.getByLabelText("Academic year")).toHaveTextContent("2027/28");
  expect(screen.getByLabelText("Opens on")).toHaveValue("2027-01-10");
  expect(screen.getByLabelText("Closes on")).toHaveValue("2027-03-31");
  expect(screen.getByLabelText("Grade 1")).toBeChecked();
  expect(screen.getByLabelText("Grade 2")).not.toBeChecked();
  expect(screen.getByLabelText("Instructions")).toHaveValue("Bring the originals to the interview.");
  expect(screen.getByLabelText("Declaration")).toHaveValue("");
  expect(screen.getByLabelText("Declaration")).toHaveAttribute("placeholder", expect.stringContaining("true and complete"));
  expect(screen.getByLabelText("Document 1 name")).toHaveValue("Birth certificate");
  expect(screen.getByLabelText("Document 1 name")).toHaveAttribute("maxLength", "120");
  expect(screen.getByLabelText("Document 1 is required")).toBeChecked();
  expect(screen.getByLabelText("Document 2 name")).toHaveValue("Last school report");
  expect(screen.getByLabelText("Document 2 is required")).not.toBeChecked();
  expect(screen.getByLabelText("Address 1")).toHaveValue("admissions@hilltop.example");
  expect(screen.getByRole("link", { name: "Email configuration" })).toHaveAttribute("href", "/settings/technical/email");
});

it("says why applications are closed and where the form is", async () => {
  await open();
  const panel = screen.getByRole("region", { name: "Where applications stand" });
  expect(within(panel).getByText("Applications are closed")).toBeInTheDocument();
  expect(within(panel).getByText("Applications open on 10 January 2027.")).toBeInTheDocument();
  const link = within(panel).getByRole("link", { name: "https://hilltop.example/apply" });
  expect(link).toHaveAttribute("href", "https://hilltop.example/apply");
  expect(link).toHaveAttribute("target", "_blank");

  const writeText = jest.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  fireEvent.click(within(panel).getByRole("button", { name: "Copy link" }));
  expect(writeText).toHaveBeenCalledWith("https://hilltop.example/apply");
  expect(await within(panel).findByRole("button", { name: "Copied" })).toBeInTheDocument();
});

it("says applications are open, and points at Website when the site is off", async () => {
  serve({ ...settings, accepting: true, not_accepting_reason: null, apply_url: null });
  await open();
  const panel = screen.getByRole("region", { name: "Where applications stand" });
  expect(within(panel).getByText("Applications are open")).toBeInTheDocument();
  expect(within(panel).getByText(/The form appears at \/apply on your website once the site is switched on\./)).toBeInTheDocument();
  expect(within(panel).getByRole("link", { name: "Open Website" })).toHaveAttribute("href", "/website");
  expect(within(panel).queryByRole("button", { name: "Copy link" })).not.toBeInTheDocument();
});

it("keeps Save off until something changes", async () => {
  await open();
  expect(saveButton()).toBeDisabled();
  type("Intake", "2028/29");
  expect(saveButton()).toBeEnabled();
  type("Intake", "2027/28 academic year");
  expect(saveButton()).toBeDisabled();
});

it("refuses a closing date before the opening date", async () => {
  await open();
  type("Closes on", "2027-01-09");
  save();
  expect(await screen.findByText("Closing date must be on or after Opening date.")).toBeInTheDocument();
  expect(put).not.toHaveBeenCalled();

  // Changing the date clears the message.
  type("Closes on", "2027-01-10");
  expect(screen.queryByText("Closing date must be on or after Opening date.")).not.toBeInTheDocument();
});

it("warns gently when the closing date has passed", async () => {
  await open();
  expect(screen.queryByText(/This date has passed/)).not.toBeInTheDocument();
  type("Opens on", "");
  type("Closes on", "2020-01-01");
  expect(screen.getByText("This date has passed, so the form is closed to families.")).toBeInTheDocument();
});

it("refuses two documents with the same name, an unnamed one and a bad address, all at once", async () => {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Add a document" }));
  type("Document 3 name", "  birth   CERTIFICATE ");
  fireEvent.click(screen.getByRole("button", { name: "Add a document" }));
  fireEvent.click(screen.getByRole("button", { name: "Add an address" }));
  type("Address 2", "not-an-email");
  fireEvent.click(screen.getByRole("button", { name: "Add an address" }));
  type("Address 3", "Admissions@Hilltop.example");
  save();

  expect(
    await screen.findByText("'birth CERTIFICATE' is asked for twice. Each document needs its own name."),
  ).toBeInTheDocument();
  expect(screen.getByText("Document name is required.")).toBeInTheDocument();
  expect(screen.getByText("Enter an email address, such as office@example.org.")).toBeInTheDocument();
  expect(screen.getByText("Admissions@Hilltop.example is listed twice.")).toBeInTheDocument();
  expect(screen.getByLabelText("Document 3 name")).toHaveAttribute("aria-invalid", "true");
  expect(put).not.toHaveBeenCalled();
});

it("sends the whole form, keeping a saved document's key and giving a new one none", async () => {
  put.mockImplementation((_path: string, body: typeof untouched) =>
    Promise.resolve({
      ...settings,
      intake_label: body.intake_label,
      declaration: body.declaration,
      grade_levels: options.grade_levels,
      documents: [
        { key: "last_report", label: "Last school report", required: true },
        { key: "passport_photo", label: "Passport photo", required: false },
        { key: "birth_certificate", label: "Birth certificate", required: true },
      ],
      notify_emails: ["head@hilltop.example"],
    }),
  );
  const toasts: string[] = [];
  const onToast = (e: Event) => toasts.push((e as CustomEvent).detail.message);
  window.addEventListener(TOAST_EVENT, onToast);

  await open();
  type("Intake", "  2028/29 academic year  ");
  type("Declaration", "  I confirm this is true.  ");
  fireEvent.click(screen.getByLabelText("Grade 2"));
  // The second document first, and required; a new one after it.
  fireEvent.click(screen.getByRole("button", { name: "Move document 2 up" }));
  fireEvent.click(screen.getByLabelText("Document 1 is required"));
  fireEvent.click(screen.getByRole("button", { name: "Add a document" }));
  type("Document 3 name", " Passport   photo ");
  fireEvent.click(screen.getByRole("button", { name: "Move document 3 up" }));
  type("Address 1", " head@hilltop.example ");
  // An address row left empty is not an address.
  fireEvent.click(screen.getByRole("button", { name: "Add an address" }));
  save();

  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put).toHaveBeenCalledWith("/admissions/settings", {
    ...untouched,
    intake_label: "2028/29 academic year",
    declaration: "I confirm this is true.",
    grade_level_ids: ["g1", "g2"],
    documents: [
      { key: "last_report", label: "Last school report", required: true },
      { label: "Passport photo", required: false },
      { key: "birth_certificate", label: "Birth certificate", required: true },
    ],
    notify_emails: ["head@hilltop.example"],
  });
  expect(Object.keys(put.mock.calls[0][1].documents[1])).not.toContain("key");

  await waitFor(() => expect(toasts).toContain("Saved"));
  expect(saveButton()).toBeDisabled();
  // The form now holds what the server saved.
  expect(screen.getByLabelText("Document 2 name")).toHaveValue("Passport photo");
  window.removeEventListener(TOAST_EVENT, onToast);
});

it("removes a document without asking, and sends the rest on Save", async () => {
  put.mockResolvedValue({ ...settings, documents: [settings.documents[1]] });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Remove document 1" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByLabelText("Document 1 name")).toHaveValue("Last school report");
  expect(saveButton()).toBeEnabled();
  save();
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put.mock.calls[0][1].documents).toEqual([{ key: "last_report", label: "Last school report", required: false }]);
});

it("clears the academic year and unticks every grade level", async () => {
  put.mockResolvedValue({ ...settings, academic_year: null, grade_levels: [] });
  await open();
  expect(screen.queryByText("Every grade level")).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("Grade 1"));
  expect(screen.getByText("Every grade level")).toBeInTheDocument();

  fireEvent.click(screen.getByLabelText("Academic year"));
  fireEvent.mouseDown(await screen.findByText("—", { selector: "li span" }));
  expect(screen.getByLabelText("Academic year")).toHaveTextContent("—");
  save();
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put.mock.calls[0][1]).toMatchObject({ academic_year_id: null, grade_level_ids: [] });
});

it("shows the API's messages under their fields and clears one when its field changes", async () => {
  put.mockRejectedValue(
    new ApiError("Invalid.", 422, null, {
      fields: {
        closes_on: "Closing date must be on or after Opening date.",
        is_open: "Add grade levels in School before opening applications: there is nothing to apply for yet.",
        documents: "'Birth certificate' is asked for twice. Each document needs its own name.",
        notify_emails: "Email is not an email address.",
        "documents.1.label": "Label must be 120 characters or fewer.",
      },
    }),
  );
  await open();
  type("Intake", "2028/29");
  save();
  expect(await screen.findByText("Closing date must be on or after Opening date.")).toBeInTheDocument();
  expect(screen.getByText(/Add grade levels in School before opening applications/)).toBeInTheDocument();
  expect(screen.getByText("'Birth certificate' is asked for twice. Each document needs its own name.")).toBeInTheDocument();
  expect(screen.getByText("Email is not an email address.")).toBeInTheDocument();
  expect(screen.getByText("Label must be 120 characters or fewer.")).toBeInTheDocument();
  expect(screen.getByLabelText("Document 2 name")).toHaveAttribute("aria-invalid", "true");

  type("Closes on", "2027-04-30");
  expect(screen.queryByText("Closing date must be on or after Opening date.")).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("Take applications"));
  expect(screen.queryByText(/Add grade levels in School before opening applications/)).not.toBeInTheDocument();
});

it("shows an error no field owns above the form", async () => {
  put.mockRejectedValue(new ApiError("You can't change these settings.", 403));
  await open();
  type("Intake", "2028/29");
  save();
  expect(await screen.findByText("You can't change these settings.")).toBeInTheDocument();
});

it("explains that applications can't be opened while the school has no grade levels", async () => {
  serve({ ...settings, is_open: false, grade_levels: [] }, { ...options, grade_levels: [] });
  await open();
  expect(screen.getByText(/The school has no grade levels yet/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Add grade levels" })).toHaveAttribute("href", "/school/config/grade-levels");

  fireEvent.click(screen.getByLabelText("Take applications"));
  save();
  expect(
    await screen.findByText("Add grade levels in School before opening applications: there is nothing to apply for yet."),
  ).toBeInTheDocument();
  expect(put).not.toHaveBeenCalled();
});

it("stops at the most documents and addresses the form takes, and says why", async () => {
  serve({ ...settings, documents: [], notify_emails: [] });
  await open();
  expect(screen.getByText("No documents are asked for.")).toBeInTheDocument();
  expect(screen.getByText("Nobody is told.")).toBeInTheDocument();
  const addDocument = screen.getByRole("button", { name: "Add a document" });
  for (let i = 0; i < 8; i += 1) fireEvent.click(addDocument);
  expect(addDocument).toBeDisabled();
  expect(addDocument).toHaveAttribute("title", "The form can ask for up to 8 documents");
  const addAddress = screen.getByRole("button", { name: "Add an address" });
  for (let i = 0; i < 10; i += 1) fireEvent.click(addAddress);
  expect(addAddress).toBeDisabled();
});

it("discards changes back to the saved values", async () => {
  await open();
  type("Intake", "Something else");
  fireEvent.click(screen.getByRole("button", { name: "Remove document 2" }));
  fireEvent.click(screen.getByRole("button", { name: "Discard" }));
  fireEvent.click(await screen.findByRole("button", { name: "Leave" }));
  expect(screen.getByLabelText("Intake")).toHaveValue("2027/28 academic year");
  expect(screen.getByLabelText("Document 2 name")).toHaveValue("Last school report");
  expect(saveButton()).toBeDisabled();
});

it("is read-only for someone who can't configure", async () => {
  permissions = ["read"];
  await open();
  expect(screen.getByText(/You can see these settings but not change them/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Add a document" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Remove document 1" })).not.toBeInTheDocument();
  for (const label of ["Take applications", "Intake", "Opens on", "Closes on", "Grade 1", "Instructions", "Declaration", "Document 1 name", "Document 1 is required", "Address 1"]) {
    expect(screen.getByLabelText(label)).toBeDisabled();
  }
  expect(screen.getByLabelText("Academic year")).toBeDisabled();
});

it("refuses someone with no access to admissions", async () => {
  permissions = [];
  render(<SettingsForm />);
  await waitFor(() => expect(screen.queryByLabelText("Intake")).not.toBeInTheDocument());
  expect(get).not.toHaveBeenCalledWith("/admissions/settings");
});

describe("the application fee", () => {
  it("says what is wrong with the amount, all without changing what was typed", async () => {
    await open();
    for (const [typed, message] of [
      ["15o", "Application fee must be an amount, such as 150.00."],
      ["-20", "Application fee can't be negative."],
      ["12.345", "Application fee can have at most 2 decimal places."],
      ["99999999999", "Application fee can be at most 9,999,999,999.99."],
    ]) {
      type("Application fee", typed);
      expect(screen.getByLabelText("Application fee")).toHaveValue(typed);
      save();
      expect(await screen.findByText(message)).toBeInTheDocument();
    }
    expect(put).not.toHaveBeenCalled();
  });

  it("names a wrong fee and the missing income account at once", async () => {
    await open();
    type("Application fee", "50.555");
    save();
    expect(await screen.findByText("Application fee can have at most 2 decimal places.")).toBeInTheDocument();
    expect(screen.getByText("Income account is required when there is an application fee.")).toBeInTheDocument();
    expect(put).not.toHaveBeenCalled();
  });

  it("asks for the income account, then sends the fee with it", async () => {
    put.mockResolvedValue({
      ...settings,
      application_fee: 150,
      fee_income_account: { id: "acc-4180", name: "4180 Application fees" },
      fee_before_review: true,
    });
    await open();
    expect(screen.getByLabelText("Review only paid applications")).toBeDisabled();
    expect(screen.getByText(/Online payments aren.t set up/)).toBeInTheDocument();

    type("Application fee", "150");
    save();
    expect(await screen.findByText("Income account is required when there is an application fee.")).toBeInTheDocument();
    expect(put).not.toHaveBeenCalled();

    fireEvent.click(screen.getByLabelText(/Income account/));
    fireEvent.mouseDown(await screen.findByText("4180 Application fees", { selector: "li > span" }));
    fireEvent.click(screen.getByLabelText("Review only paid applications"));
    save();

    await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
    expect(put).toHaveBeenCalledWith("/admissions/settings", {
      ...untouched,
      application_fee: "150",
      fee_income_account_id: "acc-4180",
      fee_before_review: true,
    });
  });
});
