/** Sharing a record to Synapse: as soon as a chat is picked the dialog asks
 *  who in it could open the record, and when someone couldn't it says who and
 *  Share stays off — a chat where everyone can goes through. */

import { fireEvent, render, screen, waitFor } from "@/test-utils";

import { ShareToSynapseDialog } from "@/components/shared/ShareToSynapseDialog";

jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ push: jest.fn() })),
}));

jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

// A plain picker: what's under test is what happens once a chat is picked.
jest.mock("@/components/shared/SearchableSelect", () => ({
  SearchableSelect: ({
    value,
    onChange,
    options,
  }: {
    value: string;
    onChange: (v: string) => void;
    options: { value: string; label: string }[];
  }) => (
    <select aria-label="Chat" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">—</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  ),
}));

const mockCheck = jest.fn();
const mockShare = jest.fn();
jest.mock("@/lib/synapse", () => ({
  MAX_DRAFT_LENGTH: 4000,
  channelTitle: (c: { name: string }) => c.name,
  listChannels: () =>
    Promise.resolve([
      { id: "lab", name: "lab-team", channel_type: "channel" },
      { id: "vets", name: "vets", channel_type: "channel" },
    ]),
  checkShare: (p: unknown) => mockCheck(p),
  shareRecord: (p: unknown) => mockShare(p),
}));

const BLOCKED =
  "1 person in this chat doesn't have access to this record: Alice Tester. " +
  "Share it directly with the people who do instead.";

beforeEach(() => {
  jest.clearAllMocks();
  mockCheck.mockImplementation(({ channel_id }: { channel_id: string }) =>
    Promise.resolve(
      channel_id === "lab"
        ? { allowed: false, blocked: [{ id: "a" }], message: BLOCKED }
        : { allowed: true, blocked: [], message: null },
    ),
  );
  mockShare.mockResolvedValue({});
});

async function pick(chat: string) {
  const select = await screen.findByLabelText("Chat");
  await screen.findByRole("option", { name: "#lab-team" });
  fireEvent.change(select, { target: { value: chat } });
}

it("says who couldn't open it as soon as the chat is picked, and keeps Share off", async () => {
  render(<ShareToSynapseDialog resModel="veterinary_case" resId="r1" onClose={jest.fn()} />);
  await pick("lab");
  expect(await screen.findByRole("alert")).toHaveTextContent(BLOCKED);
  expect(mockCheck).toHaveBeenCalledWith({
    channel_id: "lab",
    res_model: "veterinary_case",
    res_id: "r1",
  });
  expect(screen.getByRole("button", { name: /share/i })).toBeDisabled();
  expect(mockShare).not.toHaveBeenCalled();
});

it("shares to a chat where everyone can open it", async () => {
  const onClose = jest.fn();
  render(<ShareToSynapseDialog resModel="veterinary_case" resId="r1" onClose={onClose} />);
  await pick("vets");
  const share = screen.getByRole("button", { name: /share/i });
  await waitFor(() => expect(share).toBeEnabled());
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  fireEvent.click(share);
  await waitFor(() => expect(mockShare).toHaveBeenCalled());
  expect(onClose).toHaveBeenCalled();
});
