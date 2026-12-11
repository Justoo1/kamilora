/**
 * The assistant's composer area: what it says it understands "this" to mean
 * on the current page, the starter questions it offers there (sent with the
 * page they were asked from), the plain notice when the page's area is out of
 * the user's reach, and the AI notice under every composer.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { ChatThread } from "@/app/(dashboard)/ai-assistant/components/ChatThread";
import * as ai from "@/lib/ai-assistant";

jest.mock("@/lib/ai-assistant", () => ({
  ...jest.requireActual("@/lib/ai-assistant"),
  getConversation: jest.fn(),
  getAssistantContext: jest.fn(),
  getDigest: jest.fn(),
  sendMessage: jest.fn(),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u-1", email: "riley@test.com", groups: [] },
      accessToken: "token",
    },
  }),
}));

jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: true,
    canCreate: true,
    canUpdate: false,
    canDelete: false,
    canSeePersonalData: false,
    has: (action: string) => action === "read" || action === "create",
  }),
}));

class MockEventSource {
  onerror: (() => void) | null = null;
  addEventListener() {}
  removeEventListener() {}
  close() {}
}
beforeAll(() => {
  // @ts-expect-error - assigning a stub onto the global
  global.EventSource = MockEventSource;
  Element.prototype.scrollIntoView = jest.fn();
});

const RECORD_PATH = "/qadm/capas/0b6f3c1e-4a57-4d2b-9a43-2f1d5c7e8a90";

beforeEach(() => {
  jest.clearAllMocks();
  (ai.getConversation as jest.Mock).mockResolvedValue({
    id: "c-1",
    title: null,
    provider: null,
    archived_at: null,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: null,
    messages: [],
    pending_actions: [],
    active_apps: [],
  });
  (ai.getDigest as jest.Mock).mockResolvedValue({
    date: "2026-12-01",
    items: [],
    daily_digest_email: false,
    email_available: true,
  });
  (ai.sendMessage as jest.Mock).mockResolvedValue({
    conversation_id: "c-1",
    message_id: "m-1",
  });
});

it("says which record it is asking about and sends a starter question with the page", async () => {
  (ai.getAssistantContext as jest.Mock).mockResolvedValue({
    page: {
      module: "qadm",
      label: "Quality Assurance (QADM)",
      accessible: true,
      entity: "capas",
      entity_label: "CAPA",
      record_id: "0b6f3c1e-4a57-4d2b-9a43-2f1d5c7e8a90",
      report: null,
      notice: null,
    },
    suggestions: ["Summarise this capa", "What is still open or overdue here?"],
    denied_areas: [],
  });

  render(<ChatThread conversationId="c-1" compact pagePath={RECORD_PATH} />);

  expect(
    await screen.findByText("Asking about this capa in Quality Assurance (QADM)"),
  ).toBeInTheDocument();
  expect(ai.getAssistantContext).toHaveBeenCalledWith(RECORD_PATH);

  fireEvent.click(await screen.findByRole("button", { name: "Summarise this capa" }));
  await waitFor(() =>
    expect(ai.sendMessage).toHaveBeenCalledWith("c-1", "Summarise this capa", RECORD_PATH),
  );
});

it("shows the no-access sentence and no starter questions on a page out of reach", async () => {
  (ai.getAssistantContext as jest.Mock).mockResolvedValue({
    page: {
      module: "accounting",
      label: "Accounting",
      accessible: false,
      entity: null,
      entity_label: null,
      record_id: null,
      report: null,
      notice:
        "You don't have access to Accounting. If you need it, ask an administrator to grant it to you.",
    },
    suggestions: [],
    denied_areas: ["Accounting"],
  });

  render(<ChatThread conversationId="c-1" compact pagePath="/accounting/invoices" />);

  expect(
    await screen.findByText(/You don't have access to Accounting\./),
  ).toBeInTheDocument();
  expect(screen.queryByText(/Asking about/)).not.toBeInTheDocument();
});

it("always carries the AI notice under the composer", async () => {
  (ai.getAssistantContext as jest.Mock).mockResolvedValue({
    page: null,
    suggestions: [],
    denied_areas: [],
  });

  render(<ChatThread conversationId="c-1" />);

  expect(await screen.findByText(/AI answers can be wrong/)).toBeInTheDocument();
  expect(ai.getAssistantContext).toHaveBeenCalledWith(null);
});

it("names the report on a report page", async () => {
  (ai.getAssistantContext as jest.Mock).mockResolvedValue({
    page: {
      module: "accounting",
      label: "Accounting",
      accessible: true,
      entity: null,
      entity_label: null,
      record_id: null,
      report: "Trial Balance",
      notice: null,
    },
    suggestions: ["Explain this report: what changed from the previous period?"],
    denied_areas: [],
  });

  render(
    <ChatThread conversationId="c-1" compact pagePath="/accounting/reports/trial-balance" />,
  );

  expect(
    await screen.findByText("Asking about the Trial Balance report in Accounting"),
  ).toBeInTheDocument();
});

it("keeps the live reply after sending even though the thread's last message is the previous answer", async () => {
  (ai.getConversation as jest.Mock).mockResolvedValue({
    id: "c-1",
    title: "Earlier",
    provider: null,
    archived_at: null,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: null,
    messages: [
      { id: "m-u", conversation_id: "c-1", role: "user", content: "hi", tool_calls: null, tool_call_id: null, provider: null, model: null, input_tokens: null, output_tokens: null, error: null, created_at: "2026-12-01T10:00:00Z" },
      { id: "m-a", conversation_id: "c-1", role: "assistant", content: "Hello Jay!", tool_calls: null, tool_call_id: null, provider: null, model: null, input_tokens: null, output_tokens: null, error: null, created_at: "2026-12-01T10:00:01Z" },
    ],
    pending_actions: [],
    active_apps: [],
  });
  (ai.getAssistantContext as jest.Mock).mockResolvedValue({ page: null, suggestions: [], denied_areas: [] });
  (ai.sendMessage as jest.Mock).mockReturnValue(new Promise(() => {})); // still sending

  render(<ChatThread conversationId="c-1" />);
  await screen.findByText("Hello Jay!");
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "What's new in SOP?" } });
  fireEvent.click(screen.getByRole("button", { name: /Send/ }));

  expect(await screen.findByText("Thinking…")).toBeInTheDocument();
  await new Promise((r) => setTimeout(r, 50));
  expect(screen.getByText("Thinking…")).toBeInTheDocument(); // not cleared by the old answer
});
