/**
 * The top-bar chat menu (Odoo's messaging systray): chats and channels split
 * by the rail, "You:" / "Name:" before the last message, followed threads
 * shown as "Channel › thread", and the All / Unread / Thread filters.
 */
import { fireEvent, render, screen, within } from "@/test-utils";

import { MessagingMenu } from "@/components/app-launcher/MessagingMenu";
import type { ChannelSummary, ThreadSummary, UserMini } from "@/lib/synapse";

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ push: mockPush })),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    formatTime: () => "9:00 AM",
    formatShortDate: (d: Date) => d.toISOString().slice(0, 10),
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { id: "me" } } }),
}));

const me: UserMini = { id: "me", full_name: "Jay Me", email: null, picture: null };
const marc: UserMini = { id: "marc", full_name: "Marc Demo", email: null, picture: null };

function chat(over: Partial<ChannelSummary>): ChannelSummary {
  return {
    id: "c",
    name: null,
    channel_type: "channel",
    is_private: false,
    description: null,
    member_count: 2,
    unread_count: 0,
    last_message: null,
    last_author: null,
    last_activity_at: "2026-11-18T10:00:00Z",
    counterpart: null,
    is_muted: false,
    is_pinned: false,
    has_draft: false,
    ...over,
  };
}

const CHATS: ChannelSummary[] = [
  chat({
    id: "general",
    name: "General",
    last_message: "Building B3, second floor",
    last_author: marc,
    unread_count: 2,
    last_activity_at: "2026-11-18T12:00:00Z",
  }),
  chat({
    id: "admins",
    name: "Administrators",
    last_message: "Done",
    last_author: me,
    last_activity_at: "2026-11-18T11:00:00Z",
  }),
  chat({
    id: "dm-marc",
    channel_type: "dm",
    counterpart: marc,
    last_message: "See you then",
    last_author: marc,
  }),
];

const THREADS: ThreadSummary[] = [
  {
    root_id: "root1",
    channel_id: "general",
    channel_name: "General",
    channel_type: "channel",
    root_author: me,
    root_preview: "Troubleshooting",
    reply_count: 3,
    last_reply: "Haha, thanks!",
    last_reply_author: marc,
    last_reply_at: "2026-11-18T12:30:00Z",
    unread_count: 0,
  },
];

jest.mock("@/lib/synapse", () => ({
  ...jest.requireActual("@/lib/synapse"),
  listChannels: jest.fn(async () => CHATS),
  listFollowedThreads: jest.fn(async () => THREADS),
}));

async function openMenu() {
  render(<MessagingMenu />);
  fireEvent.click(screen.getByRole("button", { name: /^Chats/ }));
  await screen.findByText("See you then"); // opens on Chats (DMs and groups)
}

describe("MessagingMenu", () => {
  beforeEach(() => mockPush.mockReset());

  it("lists channels with the last author, and followed threads under their channel", async () => {
    await openMenu();
    fireEvent.click(screen.getByRole("button", { name: /Channels/ }));

    expect(screen.getByText("Marc: Building B3, second floor")).toBeInTheDocument();
    expect(screen.getByText("You: Done")).toBeInTheDocument();

    // The thread row: "General › Troubleshooting", last reply by Marc.
    const thread = screen.getByTitle("General › Troubleshooting");
    expect(within(thread).getByText("Marc: Haha, thanks!")).toBeInTheDocument();

    // The DM is in Chats, not here.
    expect(screen.queryByText("See you then")).not.toBeInTheDocument();
  });

  it("shows a DM's last message without the other person's name", async () => {
    await openMenu();
    expect(screen.getByText("See you then")).toBeInTheDocument();
    expect(screen.queryByTitle("General")).not.toBeInTheDocument();
  });

  it("filters to unread chats, and to threads", async () => {
    await openMenu();
    fireEvent.click(screen.getByRole("button", { name: /Channels/ }));

    fireEvent.click(screen.getByRole("button", { name: "Unread" }));
    expect(screen.getByText("Marc: Building B3, second floor")).toBeInTheDocument();
    expect(screen.queryByText("You: Done")).not.toBeInTheDocument();
    expect(screen.queryByTitle("General › Troubleshooting")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Thread" }));
    expect(screen.getByTitle("General › Troubleshooting")).toBeInTheDocument();
    expect(screen.queryByTitle("Administrators")).not.toBeInTheDocument();
  });

  it("searches names and messages, and opens a thread in its conversation", async () => {
    await openMenu();
    fireEvent.click(screen.getByRole("button", { name: /Channels/ }));
    fireEvent.change(screen.getByLabelText("Search conversations"), {
      target: { value: "thanks" },
    });
    expect(screen.queryByTitle("Administrators")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTitle("General › Troubleshooting"));
    expect(mockPush).toHaveBeenCalledWith("/synapse/channels/general?thread=root1");
  });
});
