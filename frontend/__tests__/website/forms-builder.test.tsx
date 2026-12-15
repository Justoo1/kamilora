/**
 * The form builder: every problem is shown at once before anything is sent,
 * a saved question keeps its key while a new one is sent without, moving a
 * question changes the saved order, and the messages spreadsheet has one
 * column per question.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { FormBuilder } from "@/components/website/forms/FormBuilder";
import {
  blankDraft,
  buildExportSheet,
  draftFrom,
  exportFileName,
  move,
  newQuestion,
  payloadFrom,
  questionKey,
  serverErrors,
  validateDraft,
} from "@/components/website/forms/form-model";
import type { WebForm } from "@/lib/website";

const mockPush = jest.fn();
let mockParams: { id?: string } = {};

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website/forms/new"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
  useParams: jest.fn(() => mockParams),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => `date:${iso}`,
    formatDateTime: (iso: string) => `at:${iso}`,
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "web@test.com",
        full_name: "Web Manager",
        is_admin: false,
        groups: [{ app_name: "website", permissions: ["read", "create", "update", "delete"] }],
      },
      accessToken: "token",
    },
  }),
}));

jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: ({ resModel, resId }: { resModel: string; resId: string }) => (
    <div data-testid="chatter">{`${resModel}:${resId}`}</div>
  ),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), post: jest.fn(), put: jest.fn(), patch: jest.fn(), delete: jest.fn() },
}));

import { ApiError, apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;
const patch = apiClient.patch as jest.Mock;
const del = apiClient.delete as jest.Mock;

const saved: WebForm = {
  id: "form-1",
  name: "Contact us",
  is_active: true,
  field_count: 2,
  submission_count: 5,
  new_count: 2,
  used_on: ["Contact"],
  updated_at: "2026-03-01T10:00:00Z",
  fields: [
    { key: "your_name", label: "Your name", type: "text", required: true, help_text: null, placeholder: null, options: [] },
    { key: "email", label: "Email", type: "email", required: true, help_text: "So we can answer", placeholder: null, options: [] },
  ],
  submit_label: "Send",
  success_message: "Thank you. We have received your message.",
  notify_emails: ["office@example.org"],
};

const previewData = {
  site: {
    theme: { primary: "#1d4ed8", accent: "#f59e0b", background: "#ffffff", text: "#111827", fonts: "modern", buttons: "rounded", header: "standard" },
    on_primary: "#ffffff",
    on_accent: "#000000",
  },
  news: [],
  events: [],
  forms: {},
  sources: {},
};

beforeEach(() => {
  jest.clearAllMocks();
  mockParams = {};
  get.mockImplementation((path: string) => {
    if (path === "/website/site") return Promise.resolve({ exists: true, site: { id: "site-1", name: "Site" } });
    if (path === "/website/preview") return Promise.resolve(previewData);
    if (path === "/website/forms/form-1") return Promise.resolve(saved);
    if (path === "/website/forms/gone") return Promise.reject(new ApiError("Form not found.", 404));
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

/** Pick a kind of answer for the question whose picker is the `nth` on screen. */
function chooseKind(label: string, nth = 0) {
  fireEvent.click(screen.getAllByLabelText("Kind of answer")[nth]);
  fireEvent.mouseDown(screen.getAllByText(label).find((el) => el.closest("li"))!.closest("li")!);
}

describe("a new form", () => {
  it("shows every problem at once and sends nothing", async () => {
    render(<FormBuilder />);
    fireEvent.click(await screen.findByRole("button", { name: "Create form" }));
    expect(screen.getByText("Name is required.")).toBeInTheDocument();
    expect(screen.getByText("Add at least one question.")).toBeInTheDocument();

    // A choice with one option, and an address that is not one.
    fireEvent.click(screen.getByRole("button", { name: /Add question/ }));
    chooseKind("Choice from a list");
    fireEvent.change(screen.getByLabelText("Question 1: option 1"), { target: { value: "Red" } });
    fireEvent.click(screen.getByRole("button", { name: /Add address/ }));
    fireEvent.change(screen.getByLabelText("Address 1"), { target: { value: "nope" } });
    fireEvent.click(screen.getByRole("button", { name: "Create form" }));

    expect(screen.getByText("Name is required.")).toBeInTheDocument();
    expect(screen.getByText("Label is required.")).toBeInTheDocument();
    expect(screen.getByText("A choice needs at least two options.")).toBeInTheDocument();
    expect(screen.getByText("'nope' is not an email address.")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("4 things need fixing");

    // The same option twice, whatever the capitals.
    fireEvent.change(screen.getByLabelText("Question 1: option 2"), { target: { value: " red " } });
    fireEvent.click(screen.getByRole("button", { name: "Create form" }));
    expect(screen.getByText("Option 'red' is listed twice.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    // An error goes when its field changes.
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "Enquiry" } });
    expect(screen.queryByText("Name is required.")).not.toBeInTheDocument();
  });

  it("creates the form with new questions sent without a key", async () => {
    post.mockResolvedValue({ ...saved, id: "form-9" });
    render(<FormBuilder />);
    fireEvent.change(await screen.findByLabelText(/^Name/), { target: { value: "  Enquiry  " } });
    fireEvent.click(screen.getByRole("button", { name: /Add question/ }));
    fireEvent.change(screen.getByLabelText(/^Label/), { target: { value: "Colour" } });
    chooseKind("Choice from a list");
    fireEvent.change(screen.getByLabelText("Colour: option 1"), { target: { value: "Red" } });
    fireEvent.change(screen.getByLabelText("Colour: option 2"), { target: { value: "Blue" } });
    fireEvent.click(screen.getByRole("button", { name: /Add address/ }));
    fireEvent.change(screen.getByLabelText("Address 1"), { target: { value: " Office@Example.org " } });
    fireEvent.click(screen.getByRole("button", { name: "Create form" }));

    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(post).toHaveBeenCalledWith("/website/forms", {
      name: "Enquiry",
      fields: [
        { key: null, label: "Colour", type: "choice", required: false, help_text: null, placeholder: null, options: ["Red", "Blue"] },
      ],
      submit_label: "Send",
      success_message: "Thank you. We have received your message.",
      notify_emails: ["office@example.org"],
      is_active: true,
    });
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/website/forms/form-9"));
  });

  it("puts the server's message under the field it names", async () => {
    post.mockRejectedValue(
      new ApiError("A form named 'Enquiry' already exists.", 422, null, {
        fields: { name: "A form named 'Enquiry' already exists." },
      }),
    );
    render(<FormBuilder />);
    fireEvent.change(await screen.findByLabelText(/^Name/), { target: { value: "Enquiry" } });
    fireEvent.click(screen.getByRole("button", { name: /Add question/ }));
    fireEvent.change(screen.getByLabelText(/^Label/), { target: { value: "Message" } });
    fireEvent.click(screen.getByRole("button", { name: "Create form" }));
    expect(await screen.findByText("A form named 'Enquiry' already exists.")).toBeInTheDocument();
  });

  it("draws the form as visitors see it while it is edited", async () => {
    render(<FormBuilder />);
    expect(await screen.findByText("Add a question to see the form.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Add question/ }));
    fireEvent.change(screen.getByLabelText(/^Label/), { target: { value: "Your phone" } });
    const preview = screen.getByRole("region", { name: "Preview" });
    await waitFor(() => expect(preview).toHaveTextContent("Your phone"));
    expect(preview).toHaveTextContent("Send");
  });
});

describe("a saved form", () => {
  beforeEach(() => {
    mockParams = { id: "form-1" };
  });

  it("keeps saved keys, sends null for a new question, and saves the new order", async () => {
    patch.mockImplementation((_path: string, body: Partial<WebForm>) => Promise.resolve({ ...saved, ...body }));
    render(<FormBuilder />);
    const save = await screen.findByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    expect(screen.getByTestId("chatter")).toHaveTextContent("web_forms:form-1");

    fireEvent.click(screen.getByRole("button", { name: /Add question/ }));
    fireEvent.change(screen.getAllByLabelText(/^Label/)[2], { target: { value: "Phone" } });
    chooseKind("Phone", 2);
    // Email first; a renamed question keeps its key.
    fireEvent.click(screen.getByRole("button", { name: "Move Email up" }));
    fireEvent.change(screen.getAllByLabelText(/^Label/)[1], { target: { value: "Full name" } });

    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
    const [path, body] = patch.mock.calls[0];
    expect(path).toBe("/website/forms/form-1");
    // Only what changed is sent.
    expect(Object.keys(body)).toEqual(["fields"]);
    expect(body.fields.map((f: { key: string | null; label: string }) => [f.key, f.label])).toEqual([
      ["email", "Email"],
      ["your_name", "Full name"],
      [null, "Phone"],
    ]);
    expect(body.fields[2].type).toBe("phone");
    await waitFor(() => expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled());
  });

  it("duplicates a question as a new one and removes one", async () => {
    patch.mockImplementation((_path: string, body: Partial<WebForm>) => Promise.resolve({ ...saved, ...body }));
    render(<FormBuilder />);
    await screen.findByRole("button", { name: "Save changes" });
    fireEvent.click(screen.getByRole("button", { name: "Duplicate Email" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove Your name" }));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
    expect(
      patch.mock.calls[0][1].fields.map((f: { key: string | null; label: string }) => [f.key, f.label]),
    ).toEqual([
      ["email", "Email"],
      [null, "Email (copy)"],
    ]);
  });

  it("shows the server's reason when the form is on a page and can't be deleted", async () => {
    del.mockRejectedValue(
      new ApiError("This form is on the page 'Contact'. Take it off the page first, or switch the form off to stop it taking messages.", 409),
    );
    render(<FormBuilder />);
    fireEvent.click(await screen.findByRole("button", { name: /^Delete/ }));
    expect(screen.getByText("Delete Contact us?")).toBeInTheDocument();
    expect(del).not.toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole("button", { name: "Delete" }).at(-1)!);
    expect(await screen.findByText(/Take it off the page first, or switch the form off/)).toBeInTheDocument();
    expect(del).toHaveBeenCalledWith("/website/forms/form-1");
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("links to this form's messages", async () => {
    render(<FormBuilder />);
    const link = await screen.findByRole("link", { name: /Messages \(5, 2 new\)/ });
    expect(link).toHaveAttribute("href", "/website/messages?form_id=form-1");
    expect(screen.getByRole("button", { name: /Export messages/ })).toBeInTheDocument();
  });

  it("says when the export holds only the newest messages", async () => {
    jest.doMock("@/components/website/forms/export-xlsx", () => ({ downloadExport: jest.fn() }));
    const answer = (path: string) =>
      path.endsWith("/export")
        ? Promise.resolve({
            form: "Enquiry",
            total: 7000,
            truncated: true,
            columns: [{ key: "your_name", label: "Your name" }],
            rows: [{ received: "2026-03-01T09:00:00Z", status: "New", answers: { your_name: "Ama" } }],
          })
        : null;
    const before = (apiClient.get as jest.Mock).getMockImplementation();
    (apiClient.get as jest.Mock).mockImplementation((path: string) => answer(path) ?? before?.(path));
    render(<FormBuilder />);
    fireEvent.click(await screen.findByRole("button", { name: /Export messages/ }));
    expect(
      await screen.findByText("This form has 7000 messages. The file holds the newest 1; older ones are not in it."),
    ).toBeInTheDocument();
  });

  it("says so when the form doesn't exist", async () => {
    mockParams = { id: "gone" };
    render(<FormBuilder />);
    expect(await screen.findByText(/doesn't exist or was deleted/)).toBeInTheDocument();
  });
});

describe("the form's rules", () => {
  it("accepts a form the server would accept", () => {
    expect(validateDraft(draftFrom(saved))).toEqual({});
  });

  it("names every problem in a draft", () => {
    const draft = blankDraft();
    const choice = { ...newQuestion("choice"), label: "Colour" };
    choice.options[0].text = "Red";
    choice.options[1].text = "RED";
    const blank = newQuestion("text");
    draft.questions = [choice, blank];
    draft.submit_label = "  ";
    draft.success_message = "";
    draft.notify = [
      { uid: "a", text: "ok@example.org" },
      { uid: "b", text: "two words@example.org" },
      { uid: "c", text: "" },
    ];
    expect(validateDraft(draft)).toEqual({
      name: "Name is required.",
      [questionKey(choice.uid, "options")]: "Option 'RED' is listed twice.",
      [questionKey(blank.uid, "label")]: "Label is required.",
      submit_label: "Button text is required.",
      success_message: "Thank-you message is required.",
      "e.b": "'two words@example.org' is not an email address.",
    });
  });

  it("sends a consent box as required and drops what a kind has no use for", () => {
    const draft = blankDraft();
    const consent = { ...newQuestion("consent"), label: "I agree", required: false, placeholder: "x" };
    const text = { ...newQuestion("text"), label: " Name ", options: [{ uid: "o", text: "left over" }] };
    draft.name = "F";
    draft.questions = [consent, text];
    expect(payloadFrom(draft).fields).toEqual([
      { key: null, label: "I agree", type: "consent", required: true, help_text: null, placeholder: null, options: [] },
      { key: null, label: "Name", type: "text", required: false, help_text: null, placeholder: null, options: [] },
    ]);
  });

  it("moves an item and leaves the list alone when the move is impossible", () => {
    expect(move(["a", "b", "c"], 2, 0)).toEqual(["c", "a", "b"]);
    const list = ["a", "b"];
    expect(move(list, 0, -1)).toBe(list);
  });

  it("puts a server error on the question it is about", () => {
    const draft = draftFrom(saved);
    const errors = serverErrors(
      { "fields.1.options": "A choice needs at least two options.", "notify_emails.0": "Bad address.", fields: "Two questions have the key 'email'." },
      draft,
    );
    expect(errors).toEqual({
      [questionKey(draft.questions[1].uid, "options")]: "A choice needs at least two options.",
      notify_emails: "Bad address.",
      fields: "Two questions have the key 'email'.",
    });
  });
});

describe("the messages spreadsheet", () => {
  it("has Received, Status, then a column per question, in the company's date format", () => {
    const sheet = buildExportSheet(
      {
        total: 2,
        truncated: false,
        form: "Contact us",
        columns: [
          { key: "your_name", label: "Your name" },
          { key: "email", label: "Email" },
          { key: "old_question", label: "Fax" },
        ],
        rows: [
          { received: "2026-03-02T09:00:00+00:00", status: "New", answers: { your_name: "Ama", email: "ama@example.org" } },
          { received: "2026-03-01T09:00:00+00:00", status: "Replied", answers: { your_name: "=SUM(A1)", old_question: "Yes" } },
        ],
      },
      (iso) => `at:${iso}`,
    );
    expect(sheet.header).toEqual(["Received", "Status", "Your name", "Email", "Fax"]);
    expect(sheet.rows).toEqual([
      ["at:2026-03-02T09:00:00+00:00", "New", "Ama", "ama@example.org", ""],
      ["at:2026-03-01T09:00:00+00:00", "Replied", "=SUM(A1)", "", "Yes"],
    ]);
  });

  it("names the file after the form", () => {
    expect(exportFileName("Contact us!")).toBe("contact-us-messages.xlsx");
    expect(exportFileName("???")).toBe("form-messages.xlsx");
  });
});
