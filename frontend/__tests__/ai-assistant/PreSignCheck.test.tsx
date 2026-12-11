/**
 * "Check for gaps" in a signature dialog: lists what the automatic checks
 * found, says plainly when they found nothing (without calling the record
 * ready), and is hidden from users without the assistant.
 */

import { fireEvent, render, screen } from "@/test-utils";
import { PreSignCheck } from "@/components/shared/PreSignCheck";
import * as ai from "@/lib/ai-assistant";

jest.mock("@/lib/ai-assistant", () => ({
  ...jest.requireActual("@/lib/ai-assistant"),
  getRecordCheck: jest.fn(),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u-1", email: "r@test.com", groups: [], enabled_apps: null },
      accessToken: "t",
    },
  }),
}));
let canRead = true;
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead,
    canCreate: canRead,
    canUpdate: false,
    canDelete: false,
    canSeePersonalData: false,
    has: () => canRead,
  }),
}));

const RECORD = { module: "qadm", entity: "capas", recordId: "c-1" };

beforeEach(() => {
  jest.clearAllMocks();
  canRead = true;
});

it("lists the findings", async () => {
  (ai.getRecordCheck as jest.Mock).mockResolvedValue({
    findings: [
      { rule: "narrative_empty", field: "root_cause", message: "Root cause is empty — the signature vouches for it." },
    ],
  });
  render(<PreSignCheck record={RECORD} />);
  fireEvent.click(screen.getByRole("button", { name: /Check this record for gaps/ }));
  expect(await screen.findByText(/1 thing to look at before signing/)).toBeInTheDocument();
  expect(screen.getByText(/Root cause is empty/)).toBeInTheDocument();
  expect(ai.getRecordCheck).toHaveBeenCalledWith(RECORD);
});

it("says nothing was found without calling it ready", async () => {
  (ai.getRecordCheck as jest.Mock).mockResolvedValue({ findings: [] });
  render(<PreSignCheck record={RECORD} />);
  fireEvent.click(screen.getByRole("button", { name: /Check this record for gaps/ }));
  expect(
    await screen.findByText(/found nothing\. You decide whether it is ready to sign/),
  ).toBeInTheDocument();
});

it("is hidden without the assistant", () => {
  canRead = false;
  render(<PreSignCheck record={RECORD} />);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});
