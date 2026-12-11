/**
 * "Draft with AI": asks for a draft of the field from its record, shows it
 * with the check-every-fact warning, and Insert hands the text to the form
 * (which the person still saves). Hidden without the assistant's create right.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { AiDraftButton } from "@/components/shared/AiDraftButton";
import * as ai from "@/lib/ai-assistant";

jest.mock("@/lib/ai-assistant", () => ({
  ...jest.requireActual("@/lib/ai-assistant"),
  startDraft: jest.fn(),
  getDraft: jest.fn(),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u-1", email: "riley@test.com", groups: [], enabled_apps: null },
      accessToken: "token",
    },
  }),
}));

let canCreate = true;
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: true,
    canCreate,
    canUpdate: false,
    canDelete: false,
    canSeePersonalData: false,
    has: () => canCreate,
  }),
}));

const RECORD = { module: "deviation_tracker", entity: "deviations", recordId: "d-1" };

beforeEach(() => {
  jest.clearAllMocks();
  canCreate = true;
});

it("drafts from the record and inserts the text into the field", async () => {
  (ai.startDraft as jest.Mock).mockResolvedValue({ draft_id: "dr-1" });
  (ai.getDraft as jest.Mock).mockResolvedValue({
    status: "done",
    text: "No impact on study data. [to confirm] animal welfare.",
    error: null,
  });
  const onInsert = jest.fn();

  render(
    <AiDraftButton
      fieldLabel="Impact Assessment"
      currentText=""
      record={RECORD}
      onInsert={onInsert}
    />,
  );

  fireEvent.click(screen.getByRole("button", { name: /Draft with AI/ }));
  fireEvent.change(screen.getByPlaceholderText(/Impact on study data/), {
    target: { value: "Cover study data" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Draft" }));

  await waitFor(() =>
    expect(ai.startDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        field_label: "Impact Assessment",
        instructions: "Cover study data",
        module: "deviation_tracker",
        entity: "deviations",
        record_id: "d-1",
      }),
    ),
  );
  expect(await screen.findByText(/No impact on study data/)).toBeInTheDocument();
  expect(screen.getByText(/check every fact before you save/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Insert" }));
  expect(onInsert).toHaveBeenCalledWith(
    "No impact on study data. [to confirm] animal welfare.",
  );
});

it("shows the reason when a draft cannot be made", async () => {
  (ai.startDraft as jest.Mock).mockResolvedValue({ draft_id: "dr-2" });
  (ai.getDraft as jest.Mock).mockResolvedValue({
    status: "error",
    text: null,
    error: "You can't open that record through the assistant.",
  });

  render(<AiDraftButton fieldLabel="Impact Assessment" record={RECORD} onInsert={jest.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: /Draft with AI/ }));
  fireEvent.click(screen.getByRole("button", { name: "Draft" }));

  expect(
    await screen.findByText("You can't open that record through the assistant."),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Insert" })).not.toBeInTheDocument();
});

it("is hidden for someone who can't use the assistant", () => {
  canCreate = false;
  render(<AiDraftButton fieldLabel="Impact Assessment" onInsert={jest.fn()} />);
  expect(screen.queryByRole("button", { name: /Draft with AI/ })).not.toBeInTheDocument();
});
