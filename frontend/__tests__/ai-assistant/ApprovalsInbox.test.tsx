/**
 * The approvals inbox lists every assistant action waiting for the user,
 * with the conversation it waits in, and opens that conversation; it is
 * absent when nothing waits.
 */

import { fireEvent, render, screen } from "@/test-utils";
import { ApprovalsInbox } from "@/app/(dashboard)/ai-assistant/components/ApprovalsInbox";
import * as ai from "@/lib/ai-assistant";

jest.mock("@/lib/ai-assistant", () => ({
  ...jest.requireActual("@/lib/ai-assistant"),
  listPendingActions: jest.fn(),
}));

beforeEach(() => jest.clearAllMocks());

it("lists waiting actions and opens their conversation", async () => {
  (ai.listPendingActions as jest.Mock).mockResolvedValue([
    {
      id: "a-1",
      conversation_id: "c-7",
      conversation_title: "Book room 104",
      tool_name: "create_record",
      arguments: {},
      preview: "Create reservation for Room 104, 2026-12-03 → 2026-12-05",
      status: "pending",
      expires_at: new Date(Date.now() + 20 * 60000).toISOString(),
      decided_at: null,
      created_at: new Date().toISOString(),
    },
  ]);
  const onOpen = jest.fn();

  render(<ApprovalsInbox selectedId={null} onOpen={onOpen} />);

  expect(await screen.findByText("Waiting for your approval (1)")).toBeInTheDocument();
  expect(screen.getByText(/Book room 104 · expires in (19|20) min/)).toBeInTheDocument();
  fireEvent.click(screen.getByText(/Create reservation for Room 104/));
  expect(onOpen).toHaveBeenCalledWith("c-7");
});

it("shows nothing when no action waits", async () => {
  (ai.listPendingActions as jest.Mock).mockResolvedValue([]);
  const { container } = render(<ApprovalsInbox selectedId={null} onOpen={jest.fn()} />);
  await new Promise((r) => setTimeout(r, 0));
  expect(container).toBeEmptyDOMElement();
});
