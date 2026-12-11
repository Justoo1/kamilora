/**
 * The thread pane names the topic being replied to under its "Thread" heading:
 * the post's subject, else the start of the message.
 */
import { render, screen } from "@/test-utils";

import { ThreadPane } from "@/app/(dashboard)/synapse/components/conversation/ThreadPane";
import { type ChannelMessage, fetchThread } from "@/lib/synapse";

jest.mock("@/lib/synapse", () => ({
  ...jest.requireActual("@/lib/synapse"),
  fetchThread: jest.fn(),
  markThreadRead: jest.fn(() => Promise.resolve()),
  resolveRecords: jest.fn(() => Promise.resolve([])),
}));
jest.mock("@/app/(dashboard)/synapse/components/conversation/useTyping", () => ({
  useTypingSignal: () => () => {},
  useTypingNames: () => [],
  TypingIndicator: () => null,
}));

const fetchThreadMock = fetchThread as jest.MockedFunction<typeof fetchThread>;

function root(overrides: Partial<ChannelMessage>): ChannelMessage {
  return {
    id: "m1",
    channel_id: "c1",
    author: { id: "u2", full_name: "Alfred", email: null, picture: null },
    body: "it is still going to show on a small portion\nof the real estate",
    reply_to_id: null,
    reply_to: null,
    edited_at: null,
    deleted_at: null,
    created_at: "2026-11-23T10:16:00Z",
    attachments: [],
    reactions: [],
    thread_root_id: null,
    thread: null,
    pinned_at: null,
    pinned_by: null,
    kind: "user",
    source_app: null,
    record_refs: [],
    mentions: [],
    subject: null,
    is_announcement: false,
    ...overrides,
  };
}

function renderPane() {
  render(
    <ThreadPane
      channelId="c1"
      rootId="m1"
      myId="u1"
      myUser={null}
      amAdmin={false}
      dayKey={(iso) => iso.slice(0, 10)}
      timeLabel={() => "10:16"}
      onClose={() => {}}
    />,
  );
}

describe("ThreadPane topic", () => {
  it("shows the post's subject under the heading", async () => {
    fetchThreadMock.mockResolvedValue({
      root: root({ subject: "New topic" }),
      replies: [],
      following: true,
      has_older: false,
    });
    renderPane();
    const heading = screen.getByRole("heading", { name: "Thread" });
    const topic = await screen.findByTitle("New topic");
    expect(heading.parentElement).toContainElement(topic);
  });

  it("falls back to the start of the message on one line", async () => {
    fetchThreadMock.mockResolvedValue({
      root: root({}),
      replies: [],
      following: true,
      has_older: false,
    });
    renderPane();
    expect(
      await screen.findByTitle("it is still going to show on a small portion of the real estate"),
    ).toBeInTheDocument();
  });
});
