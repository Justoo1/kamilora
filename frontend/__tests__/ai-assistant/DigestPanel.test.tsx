/**
 * "Needs your attention today": each count links to its register, the Ask
 * button hands its question to the chat, an empty digest says so in words,
 * and the morning-email switch saves the user's choice.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { DigestPanel } from "@/app/(dashboard)/ai-assistant/components/DigestPanel";
import * as ai from "@/lib/ai-assistant";

jest.mock("@/lib/ai-assistant", () => ({
  ...jest.requireActual("@/lib/ai-assistant"),
  getDigest: jest.fn(),
  updateAssistantPreferences: jest.fn(),
}));

jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

beforeEach(() => jest.clearAllMocks());

it("lists counts with links and asks the assistant about one", async () => {
  (ai.getDigest as jest.Mock).mockResolvedValue({
    date: "2026-12-01",
    items: [
      {
        key: "overdue_deviations",
        label: "Overdue deviations",
        count: 3,
        link: "/deviation_tracker/deviations",
        ask: "Which deviations are overdue, and who owns them?",
      },
      {
        key: "activities_today",
        label: "Your activities due today",
        count: 2,
        link: null,
        ask: null,
      },
    ],
    daily_digest_email: false,
    email_available: true,
  });
  const onAsk = jest.fn();

  render(<DigestPanel onAsk={onAsk} />);

  const link = await screen.findByRole("link", { name: "Overdue deviations" });
  expect(link).toHaveAttribute("href", "/deviation_tracker/deviations");
  expect(screen.getByText("3")).toBeInTheDocument();
  expect(screen.getByText("Your activities due today")).toBeInTheDocument();

  fireEvent.click(
    screen.getByRole("button", {
      name: "Ask the assistant: Which deviations are overdue, and who owns them?",
    }),
  );
  expect(onAsk).toHaveBeenCalledWith("Which deviations are overdue, and who owns them?");
});

it("says when nothing needs attention, and saves the morning email choice", async () => {
  (ai.getDigest as jest.Mock).mockResolvedValue({
    date: "2026-12-01",
    items: [],
    daily_digest_email: false,
    email_available: true,
  });
  (ai.updateAssistantPreferences as jest.Mock).mockResolvedValue({ daily_digest: true });

  render(<DigestPanel onAsk={jest.fn()} />);

  expect(await screen.findByText(/Nothing overdue or due soon/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "Email me this each morning" }));
  await waitFor(() =>
    expect(ai.updateAssistantPreferences).toHaveBeenCalledWith({ daily_digest: true }),
  );
});

it("explains why the email can't be switched on when the company has it off", async () => {
  (ai.getDigest as jest.Mock).mockResolvedValue({
    date: "2026-12-01",
    items: [],
    daily_digest_email: false,
    email_available: false,
  });

  render(<DigestPanel onAsk={jest.fn()} />);

  expect(await screen.findByText(/has these emails switched off/)).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: "Email me this each morning" })).toBeDisabled();
});
