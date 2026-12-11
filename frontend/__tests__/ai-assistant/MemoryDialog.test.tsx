/**
 * "What the assistant remembers": the user adds a note, forgets one after
 * confirming, and switches memory off; a server refusal shows under the field.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { MemoryButton } from "@/app/(dashboard)/ai-assistant/components/MemoryDialog";
import * as ai from "@/lib/ai-assistant";
import { ApiError } from "@/lib/api-client";

jest.mock("@/lib/ai-assistant", () => ({
  ...jest.requireActual("@/lib/ai-assistant"),
  listMemories: jest.fn(),
  addMemory: jest.fn(),
  deleteMemory: jest.fn(),
  getAssistantPreferences: jest.fn(),
  updateAssistantPreferences: jest.fn(),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

const NOTE = { id: "n-1", text: "My default study is 2126-0051", created_at: "2026-12-02T10:00:00Z" };

beforeEach(() => {
  jest.clearAllMocks();
  (ai.listMemories as jest.Mock).mockResolvedValue([NOTE]);
  (ai.getAssistantPreferences as jest.Mock).mockResolvedValue({
    daily_digest: false,
    use_memory: true,
  });
});

function open() {
  render(<MemoryButton />);
  fireEvent.click(screen.getByRole("button", { name: "What the assistant remembers" }));
}

it("adds a note", async () => {
  (ai.addMemory as jest.Mock).mockResolvedValue({ ...NOTE, id: "n-2", text: "Show USD" });
  open();
  expect(await screen.findByText(NOTE.text)).toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "New note" }), {
    target: { value: "Show USD" },
  });
  fireEvent.click(screen.getByRole("button", { name: /Remember/ }));
  await waitFor(() => expect(ai.addMemory).toHaveBeenCalledWith("Show USD"));
});

it("forgets a note only after confirming", async () => {
  (ai.deleteMemory as jest.Mock).mockResolvedValue(undefined);
  open();
  fireEvent.click(await screen.findByRole("button", { name: `Forget: ${NOTE.text}` }));
  expect(ai.deleteMemory).not.toHaveBeenCalled();
  expect(screen.getByText(/stops using it from your next question/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(ai.deleteMemory).toHaveBeenCalledWith("n-1"));
});

it("switches memory off", async () => {
  (ai.updateAssistantPreferences as jest.Mock).mockResolvedValue({
    daily_digest: false,
    use_memory: false,
  });
  open();
  const toggle = await screen.findByRole("checkbox", { name: "Use these in answers" });
  await waitFor(() => expect(toggle).not.toBeDisabled());
  fireEvent.click(toggle);
  await waitFor(() =>
    expect(ai.updateAssistantPreferences).toHaveBeenCalledWith({ use_memory: false }),
  );
});

it("shows the server's reason under the field", async () => {
  (ai.addMemory as jest.Mock).mockRejectedValue(
    new ApiError("Validation failed", 422, "validation_error", {
      fields: { text: "The assistant already remembers this." },
    }),
  );
  open();
  await screen.findByText(NOTE.text);
  fireEvent.change(screen.getByRole("textbox", { name: "New note" }), {
    target: { value: NOTE.text },
  });
  fireEvent.click(screen.getByRole("button", { name: /Remember/ }));
  expect(await screen.findByText("The assistant already remembers this.")).toBeInTheDocument();
});
