/**
 * Channel posts (ADR 0001 D4/D7 amendment): a new post can carry a subject or
 * be an announcement, and a Posts-layout card shows its latest replies.
 */
import { act, fireEvent, render, screen } from "@/test-utils";

import { Composer } from "@/app/(dashboard)/synapse/components/conversation/Composer";
import { PostCard } from "@/app/(dashboard)/synapse/components/conversation/PostCard";
import type { ChannelMessage } from "@/lib/synapse";

jest.mock("@/lib/synapse", () => ({
  ...jest.requireActual("@/lib/synapse"),
  saveDraft: jest.fn(),
  uploadAttachment: jest.fn(),
}));
jest.mock("@/app/(dashboard)/synapse/components/conversation/useTyping", () => ({
  useTypingSignal: () => () => {},
}));

describe("Composer subject and announcement", () => {
  it("sends the subject with a new post", async () => {
    const onSend = jest.fn(async () => {});
    render(
      <Composer channelId="c1" placeholder="Message" onSend={onSend} error={null} allowSubject />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Subject" }));
    fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "  Release  " } });
    const box = screen.getByPlaceholderText("Message");
    fireEvent.change(box, { target: { value: "Notes" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => {});
    expect(onSend).toHaveBeenCalledWith("Notes", [], [], {
      subject: "Release",
      isAnnouncement: false,
    });
    // Reset for the next post.
    expect(screen.queryByLabelText("Subject")).toBeNull();
  });

  it("refuses an announcement without a subject", async () => {
    const onSend = jest.fn(async () => {});
    render(
      <Composer
        channelId="c1"
        placeholder="Message"
        onSend={onSend}
        error={null}
        allowSubject
        subjectByDefault
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /Announcement/ }));
    const box = screen.getByPlaceholderText("Message");
    fireEvent.change(box, { target: { value: "All hands" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => {});
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("An announcement needs a subject.");

    fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "Town hall" } });
    expect(screen.queryByRole("alert")).toBeNull(); // cleared on change
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => {});
    expect(onSend).toHaveBeenCalledWith("All hands", [], [], {
      subject: "Town hall",
      isAnnouncement: true,
    });
  });

  it("offers no subject outside a channel", () => {
    render(<Composer channelId="c1" placeholder="Message" onSend={jest.fn()} error={null} />);
    expect(screen.queryByRole("button", { name: "Subject" })).toBeNull();
  });
});

function post(overrides: Partial<ChannelMessage> = {}): ChannelMessage {
  return {
    id: "m1",
    channel_id: "c1",
    author: { id: "u2", full_name: "Bob Tester", email: "bob@x.com", picture: null },
    body: "Details here",
    reply_to_id: null,
    reply_to: null,
    edited_at: null,
    deleted_at: null,
    created_at: "2026-11-23T09:00:00Z",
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
    subject: "Quarterly audit",
    is_announcement: false,
    ...overrides,
  };
}

function renderCard(message: ChannelMessage, onOpenThread = jest.fn()) {
  render(
    <PostCard
      message={message}
      mine={false}
      myUser={null}
      myId="u1"
      dayLabel={null}
      timeLabel={() => "09:00"}
      highlighted={false}
      canDelete={false}
      onSaveEdit={jest.fn()}
      onRequestDelete={jest.fn()}
      onOpenThread={onOpenThread}
      registerRef={() => {}}
      allowSubject
    />,
  );
  return onOpenThread;
}

describe("PostCard", () => {
  it("shows the subject, latest replies and opens the thread", () => {
    const message = post({
      thread: {
        reply_count: 5,
        last_reply_at: "2026-11-23T10:00:00Z",
        following: null,
        recent_replies: [
          {
            id: "r4",
            author: { id: "u1", full_name: "Alice", email: null, picture: null },
            snippet: "Looks good",
            is_deleted: false,
            created_at: "2026-11-23T09:30:00Z",
          },
          {
            id: "r5",
            author: { id: "u3", full_name: "Carol", email: null, picture: null },
            snippet: null,
            is_deleted: true,
            created_at: "2026-11-23T10:00:00Z",
          },
        ],
      },
    });
    const onOpenThread = renderCard(message);
    expect(screen.getByText("Quarterly audit")).toBeInTheDocument();
    expect(screen.getByText("You")).toBeInTheDocument(); // my reply
    expect(screen.getByText("Looks good")).toBeInTheDocument();
    expect(screen.getByText("This reply was deleted")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "See all 5 replies" }));
    fireEvent.click(screen.getByRole("button", { name: "Reply" }));
    expect(onOpenThread).toHaveBeenCalledTimes(2);
  });

  it("shows an announcement under its banner", () => {
    renderCard(post({ is_announcement: true, subject: "Town hall" }));
    expect(screen.getByText("Announcement:")).toBeInTheDocument();
    expect(screen.getAllByText("Town hall")).toHaveLength(1); // banner only
  });
});
