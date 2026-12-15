/** The header chip: nothing without this person's device profile; otherwise
 *  attention first, then waiting (locked or not), else "Offline ready". */

import { render, screen } from "@/test-utils";
import { OfflineStatusChip } from "@/components/offline/OfflineStatusChip";
import type { DeviceProfile } from "@/lib/offline/device";
import type { OfflineSnapshot } from "@/lib/offline/use-offline";

let mockSnapshot: OfflineSnapshot;
jest.mock("@/lib/offline/use-offline", () => ({ useOfflineState: () => mockSnapshot }));

let mockState: { status: string; user?: { id: string } };
jest.mock("@/context/auth-context", () => ({ useAuth: () => ({ state: mockState }) }));

const PROFILE = { userId: "u1", userName: "Ama Mensah" } as DeviceProfile;

function snapshot(over: Partial<OfflineSnapshot> = {}): OfflineSnapshot {
  return {
    ready: true,
    supported: true,
    profile: PROFILE,
    unlocked: true,
    online: true,
    outbox: [],
    waiting: 0,
    attention: 0,
    ...over,
  };
}

beforeEach(() => {
  mockState = { status: "authenticated", user: { id: "u1" } };
  mockSnapshot = snapshot();
});

const chip = () => screen.getByRole("link");

describe("OfflineStatusChip", () => {
  it("renders nothing on a device not set up", () => {
    mockSnapshot = snapshot({ profile: null });
    const { container } = render(<OfflineStatusChip />);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing before the device is read", () => {
    mockSnapshot = snapshot({ ready: false });
    const { container } = render(<OfflineStatusChip />);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing when the device is someone else's", () => {
    mockSnapshot = snapshot({ profile: { ...PROFILE, userId: "u9" }, waiting: 3 });
    const { container } = render(<OfflineStatusChip />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says Offline ready, linking to the Offline home", () => {
    render(<OfflineStatusChip />);
    expect(chip()).toHaveAccessibleName("Offline: Offline ready");
    expect(chip()).toHaveAttribute("title", "Offline: Offline ready");
    expect(chip()).toHaveAttribute("href", "/offline");
  });

  it("counts what waits to sync", () => {
    mockSnapshot = snapshot({ waiting: 4 });
    render(<OfflineStatusChip />);
    expect(chip()).toHaveAccessibleName("Offline: 4 waiting to sync");
    expect(chip()).toHaveTextContent("4");
  });

  it("asks to unlock when what waits can't be sent while locked", () => {
    mockSnapshot = snapshot({ waiting: 2, unlocked: false });
    render(<OfflineStatusChip />);
    expect(chip()).toHaveAccessibleName("Offline: 2 waiting · unlock to send");
  });

  it("puts what needs attention first, in the destructive tone", () => {
    mockSnapshot = snapshot({ waiting: 2, attention: 1, unlocked: false });
    render(<OfflineStatusChip />);
    expect(chip()).toHaveAccessibleName("Offline: 1 needs attention");
    expect(chip().className).toMatch(/text-destructive/);
  });

  it("uses the plural for several", () => {
    mockSnapshot = snapshot({ attention: 3 });
    render(<OfflineStatusChip />);
    expect(chip()).toHaveAccessibleName("Offline: 3 need attention");
  });

  it("stays small: a capped width and a label that truncates", () => {
    mockSnapshot = snapshot({ waiting: 12, unlocked: false });
    render(<OfflineStatusChip />);
    expect(chip().className).toMatch(/max-w-\[11rem\]/);
    expect(chip().className).toMatch(/shrink-0/);
    expect(screen.getByText("12 waiting · unlock to send").className).toMatch(/truncate/);
  });
});
