/**
 * The messages inbox and one message: the box, search, filters and sort go
 * to the server; ticked messages are filed or deleted together; a message
 * shows its answers in words and saves notes and status.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { MessageDetail, answerText, replyHref } from "@/components/website/messages/MessageDetail";
import { MessageList } from "@/components/website/messages/MessageList";

const mockSearchParams = new URLSearchParams();
const mockPush = jest.fn();
let mockParams: { id?: string } = {};
let mockPermissions = ["read", "create", "update", "delete"];

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website/messages"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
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
        groups: [{ app_name: "website", permissions: mockPermissions }],
      },
      accessToken: "token",
    },
  }),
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

const fresh = {
  id: "msg-1",
  form: { id: "form-1", name: "Contact us" },
  submitter_name: "Ama Mensah",
  submitter_email: "ama@example.org",
  preview: "Do you have places in Primary 3?",
  status: "new",
  spam_reason: null,
  created_at: "2026-03-02T09:00:00Z",
};
const answered = {
  id: "msg-2",
  form: { id: "form-1", name: "Contact us" },
  submitter_name: null,
  submitter_email: "kofi@example.org",
  preview: "Thanks for the tour",
  status: "replied",
  spam_reason: null,
  created_at: "2026-03-01T09:00:00Z",
};

const full = {
  ...fresh,
  status: "read",
  answers: [
    { key: "your_name", label: "Your name", type: "text", value: "Ama Mensah" },
    { key: "message", label: "Message", type: "long_text", value: "Do you have places\nin Primary 3?" },
    { key: "newsletter", label: "Send me the newsletter", type: "checkbox", value: false },
    { key: "consent", label: "I agree to be contacted", type: "consent", value: true },
    { key: "phone", label: "Phone", type: "phone", value: null },
  ],
  notes: null,
  page_path: "/contact",
  handled_by: { id: "user-1", name: "Web Manager" },
  updated_at: "2026-03-02T10:00:00Z",
};

const listCalls = () =>
  get.mock.calls.map(([path]) => path as string).filter((p) => p.startsWith("/website/submissions?"));
const lastQuery = () => Object.fromEntries(new URL(listCalls().at(-1)!, "http://x").searchParams);

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  mockParams = {};
  mockPermissions = ["read", "create", "update", "delete"];
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  get.mockImplementation((path: string) => {
    if (path === "/website/site") {
      return Promise.resolve({ exists: true, site: { id: "site-1", name: "Site", primary_url: "https://school.example/" } });
    }
    if (path === "/website/forms/options") {
      return Promise.resolve([
        { id: "form-1", name: "Contact us", is_active: true },
        { id: "form-2", name: "Book a visit", is_active: false },
      ]);
    }
    if (path === "/website/submissions/msg-1") return Promise.resolve(full);
    if (path === "/website/submissions/gone") return Promise.reject(new ApiError("Message not found.", 404));
    if (path.startsWith("/website/submissions?")) {
      return Promise.resolve({ items: [fresh, answered], total: 2, page: 1, size: 25, pages: 1 });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

describe("the inbox", () => {
  it("opens on the inbox, with labels not codes and new messages marked", async () => {
    render(<MessageList />);
    const row = (await screen.findByText("Ama Mensah")).closest("tr")!;
    expect(lastQuery()).toEqual({ page: "1", size: "25" });
    expect(screen.getByRole("tab", { name: "Inbox" })).toHaveAttribute("aria-selected", "true");
    expect(within(row).getByText("New")).toBeInTheDocument();
    expect(row).toHaveAttribute("data-new", "true");
    expect(within(row).getByText("at:2026-03-02T09:00:00Z")).toBeInTheDocument();
    expect(within(row).getByText("Contact us")).toBeInTheDocument();

    const other = screen.getByText("kofi@example.org").closest("tr")!;
    expect(within(other).getByText("Replied")).toBeInTheDocument();
    expect(within(other).getByText("No name")).toBeInTheDocument();
    expect(other).not.toHaveAttribute("data-new");
    expect(screen.queryByText("replied")).not.toBeInTheDocument();
  });

  it("sends the box, search, form, status and sort from the URL", async () => {
    mockSearchParams.set("box", "all");
    mockSearchParams.set("q", "primary");
    mockSearchParams.set("form_id", "form-1");
    mockSearchParams.set("status", "archived");
    mockSearchParams.set("sort", "created_at");
    mockSearchParams.set("dir", "desc");
    render(<MessageList />);
    await screen.findByText("Ama Mensah");
    expect(lastQuery()).toEqual({
      q: "primary",
      form_id: "form-1",
      status: "archived",
      box: "all",
      sort: "-created_at",
      page: "1",
      size: "25",
    });
  });

  it("never sends a status the box can't hold", async () => {
    mockSearchParams.set("status", "spam");
    render(<MessageList />);
    await screen.findByText("Ama Mensah");
    expect(lastQuery()).toEqual({ page: "1", size: "25" });
  });

  it("switches box from the tabs, and says spam is deleted after 30 days", async () => {
    render(<MessageList />);
    await screen.findByText("Ama Mensah");
    expect(screen.queryByText(/deleted automatically after 30/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Spam" }));
    await waitFor(() => expect(lastQuery().box).toBe("spam"));
    expect(screen.getByText(/Spam is deleted automatically after 30\s+days/)).toBeInTheDocument();
    // One status only in this box: no status filter.
    expect(screen.queryByLabelText("Status")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Archived" }));
    await waitFor(() => expect(lastQuery().box).toBe("archived"));
    fireEvent.click(screen.getByRole("tab", { name: "All" }));
    await waitFor(() => expect(lastQuery().box).toBe("all"));
    fireEvent.click(screen.getByRole("tab", { name: "Inbox" }));
    await waitFor(() => expect(lastQuery().box).toBeUndefined());
  });

  it("searches, filters by status and sorts by a heading", async () => {
    render(<MessageList />);
    await screen.findByText("Ama Mensah");
    fireEvent.change(screen.getByLabelText("Search messages"), { target: { value: "tour" } });
    await waitFor(() => expect(lastQuery().q).toBe("tour"));
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "replied" } });
    await waitFor(() => expect(lastQuery().status).toBe("replied"));
    for (const [heading, field] of [
      ["Name", "submitter_name"],
      ["Email", "submitter_email"],
      ["Status", "status"],
      ["Received", "created_at"],
    ]) {
      fireEvent.click(screen.getByRole("button", { name: new RegExp(`^${heading}`) }));
      await waitFor(() => expect(lastQuery().sort).toBe(field));
    }
    fireEvent.click(screen.getByRole("button", { name: /^Received/ }));
    await waitFor(() => expect(lastQuery().sort).toBe("-created_at"));
  });

  it("filters by form", async () => {
    render(<MessageList />);
    await screen.findByText("Ama Mensah");
    fireEvent.click(screen.getByRole("button", { name: /All forms/ }));
    fireEvent.mouseDown(await screen.findByText("Book a visit (switched off)"));
    await waitFor(() => expect(lastQuery().form_id).toBe("form-2"));
  });

  it("files the ticked messages together", async () => {
    post.mockResolvedValue({ updated: 2 });
    render(<MessageList />);
    await screen.findByText("Ama Mensah");
    expect(screen.queryByRole("button", { name: "Mark replied" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Select every message on this page"));
    for (const label of ["Mark read", "Mark replied", "Archive", "Mark as spam", "Delete (2)"]) {
      expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole("button", { name: "Archive" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/website/submissions/bulk-status", { ids: ["msg-1", "msg-2"], status: "archived" }),
    );
    // The selection is cleared and the list asked for again.
    await waitFor(() => expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument());
    await waitFor(() => expect(listCalls().length).toBeGreaterThan(1));
  });

  it("offers Not spam in the spam box, which moves messages back as read", async () => {
    post.mockResolvedValue({ updated: 1 });
    mockSearchParams.set("box", "spam");
    render(<MessageList />);
    await screen.findByText("Ama Mensah");
    fireEvent.click(screen.getByLabelText("Select the message from Ama Mensah"));
    expect(screen.queryByRole("button", { name: "Mark as spam" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Not spam" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/website/submissions/bulk-status", { ids: ["msg-1"], status: "read" }),
    );
  });

  it("deletes the ticked messages only after asking", async () => {
    post.mockResolvedValue({ deleted: 1, failed: [] });
    render(<MessageList />);
    await screen.findByText("Ama Mensah");
    fireEvent.click(screen.getByLabelText("Select the message from kofi@example.org"));
    fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
    expect(screen.getByText("Delete 1 message?")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/website/submissions/bulk-delete", { ids: ["msg-2"] }));
  });

  it("gives someone who can only read nothing to tick", async () => {
    mockPermissions = ["read"];
    render(<MessageList />);
    await screen.findByText("Ama Mensah");
    expect(screen.queryByLabelText("Select every message on this page")).not.toBeInTheDocument();
  });

  it("opens a message from its row", async () => {
    render(<MessageList />);
    fireEvent.click(await screen.findByText("Ama Mensah"));
    expect(mockPush).toHaveBeenCalledWith("/website/messages/msg-1");
  });
});

describe("one message", () => {
  beforeEach(() => {
    mockParams = { id: "msg-1" };
  });

  it("shows every answer with its question, tick boxes as Yes or No", async () => {
    render(<MessageDetail />);
    const answers = await screen.findByRole("region", { name: "Answers" });
    const row = (label: string) => within(answers).getByText(label).parentElement!;
    expect(row("Your name")).toHaveTextContent("Ama Mensah");
    expect(row("Message")).toHaveTextContent("Do you have places in Primary 3?");
    expect(row("Send me the newsletter")).toHaveTextContent("No");
    expect(row("I agree to be contacted")).toHaveTextContent("Yes");
    expect(row("Phone")).toHaveTextContent("No answer");

    expect(screen.getByRole("heading", { name: "Message from Ama Mensah" })).toBeInTheDocument();
    expect(screen.getByText("at:2026-03-02T09:00:00Z")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "/contact" })).toHaveAttribute("href", "https://school.example/contact");
    expect(screen.getByRole("link", { name: "Contact us" })).toHaveAttribute("href", "/website/forms/form-1");
    expect(screen.getByText("Web Manager")).toBeInTheDocument();
    expect(screen.getAllByText("Read").length).toBeGreaterThan(0);
  });

  it("offers a reply by email, then to mark the message replied", async () => {
    patch.mockResolvedValue({ ...full, status: "replied" });
    render(<MessageDetail />);
    const reply = await screen.findByRole("link", { name: /Reply by email/ });
    expect(reply).toHaveAttribute("href", "mailto:ama@example.org?subject=Re%3A%20Contact%20us");
    reply.addEventListener("click", (e) => e.preventDefault());
    fireEvent.click(reply);
    expect(screen.getByText("Mark this message as replied?")).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Mark replied" }));
    await waitFor(() => expect(patch).toHaveBeenCalledWith("/website/submissions/msg-1", { status: "replied" }));
    await waitFor(() => expect(screen.queryByText("Mark this message as replied?")).not.toBeInTheDocument());
    expect(await screen.findByRole("button", { name: "Not replied yet" })).toBeInTheDocument();
  });

  it("changes the status from its buttons", async () => {
    patch.mockResolvedValue({ ...full, status: "archived" });
    render(<MessageDetail />);
    fireEvent.click(await screen.findByRole("button", { name: "Archive" }));
    await waitFor(() => expect(patch).toHaveBeenCalledWith("/website/submissions/msg-1", { status: "archived" }));
    expect(await screen.findByRole("button", { name: "Move to inbox" })).toBeInTheDocument();
  });

  it("saves notes, trimmed, and is clean again afterwards", async () => {
    patch.mockResolvedValue({ ...full, notes: "Called her back." });
    render(<MessageDetail />);
    const notes = await screen.findByLabelText("Notes for your team");
    expect(notes).toHaveAttribute("maxlength", "4000");
    const save = screen.getByRole("button", { name: "Save notes" });
    expect(save).toBeDisabled();
    fireEvent.change(notes, { target: { value: "  Called her back.  " } });
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() => expect(patch).toHaveBeenCalledWith("/website/submissions/msg-1", { notes: "Called her back." }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Save notes" })).toBeDisabled());
    expect(screen.getByLabelText("Notes for your team")).toHaveValue("Called her back.");
  });

  it("refreshes the inbox and the dashboard once the message has loaded", async () => {
    render(
      <>
        <MessageList />
        <MessageDetail />
      </>,
    );
    await screen.findByRole("region", { name: "Answers" });
    await waitFor(() => expect(listCalls().length).toBeGreaterThanOrEqual(2));
    // The message itself is read once: refreshing must not loop.
    expect(get.mock.calls.filter(([p]) => p === "/website/submissions/msg-1")).toHaveLength(1);
  });

  it("deletes after asking and goes back to the inbox", async () => {
    del.mockResolvedValue(undefined);
    render(<MessageDetail />);
    fireEvent.click(await screen.findByRole("button", { name: /^Delete/ }));
    expect(screen.getByText("Delete this message?")).toBeInTheDocument();
    expect(del).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(del).toHaveBeenCalledWith("/website/submissions/msg-1"));
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/website/messages"));
  });

  it("shows why a message was filed as spam", async () => {
    get.mockImplementation((path: string) => {
      if (path === "/website/site") return Promise.resolve({ exists: true, site: { id: "site-1", name: "Site", primary_url: null } });
      return Promise.resolve({ ...full, status: "spam", spam_reason: "Sent too quickly to have been typed." });
    });
    render(<MessageDetail />);
    expect(await screen.findByText(/Why: Sent too quickly to have been typed\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Not spam" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
    // No public address known: the page is named, not linked.
    expect(screen.queryByRole("link", { name: "/contact" })).not.toBeInTheDocument();
  });

  it("lets someone who can only read look, not change", async () => {
    mockPermissions = ["read"];
    render(<MessageDetail />);
    expect(await screen.findByLabelText("Notes for your team")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save notes" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Delete/ })).not.toBeInTheDocument();
  });

  it("says so when the message doesn't exist", async () => {
    mockParams = { id: "gone" };
    render(<MessageDetail />);
    expect(await screen.findByText(/doesn't exist or was deleted/)).toBeInTheDocument();
  });
});

describe("helpers", () => {
  it("writes answers as text", () => {
    expect(answerText({ value: true })).toBe("Yes");
    expect(answerText({ value: false })).toBe("No");
    expect(answerText({ value: "  " })).toBeNull();
    expect(answerText({ value: null })).toBeNull();
  });

  it("makes no reply link from something that is not one address", () => {
    const form = { id: "f", name: "Contact" };
    expect(replyHref({ submitter_email: null, form })).toBeNull();
    expect(replyHref({ submitter_email: "a@b.org?bcc=x@y.org", form })).toBeNull();
    expect(replyHref({ submitter_email: "a@b.org", form })).toBe("mailto:a@b.org?subject=Re%3A%20Contact");
  });
});
