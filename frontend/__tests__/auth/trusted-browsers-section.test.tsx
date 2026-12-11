import { render, screen, fireEvent, waitFor, within } from "@/test-utils";

jest.mock("@/lib/trusted-devices", () => ({
  getTrustedDevices: jest.fn(),
  removeTrustedDevice: jest.fn(),
  removeAllTrustedDevices: jest.fn(),
}));

jest.mock("@/context/settings-context", () => {
  const formatDateTime = jest.fn((iso: string) => iso);
  return { useSettings: () => ({ formatDateTime }) };
});

import {
  getTrustedDevices,
  removeAllTrustedDevices,
  removeTrustedDevice,
} from "@/lib/trusted-devices";
import { TrustedBrowsersSection } from "@/components/auth/TrustedBrowsersSection";

const DEVICES = [
  {
    id: "d1",
    label: "Chrome on Windows",
    ip_address: "1.2.3.4",
    created_at: "2026-10-01T00:00:00Z",
    last_used_at: "2026-10-10T00:00:00Z",
    expires_at: "2026-10-31T00:00:00Z",
    current: true,
  },
  {
    id: "d2",
    label: "Safari on iPhone",
    ip_address: "5.6.7.8",
    created_at: "2026-10-02T00:00:00Z",
    last_used_at: null,
    expires_at: "2026-11-01T00:00:00Z",
    current: false,
  },
];

beforeEach(() => {
  (getTrustedDevices as jest.Mock).mockResolvedValue(DEVICES);
  (removeTrustedDevice as jest.Mock).mockResolvedValue(null);
  (removeAllTrustedDevices as jest.Mock).mockResolvedValue(null);
});

afterEach(() => jest.clearAllMocks());

describe("TrustedBrowsersSection", () => {
  it("lists trusted browsers and marks this one", async () => {
    render(<TrustedBrowsersSection />);
    expect(await screen.findByText("Chrome on Windows")).toBeInTheDocument();
    expect(screen.getByText("Safari on iPhone")).toBeInTheDocument();
    expect(screen.getByText("This browser")).toBeInTheDocument();
  });

  it("removes one browser after confirming", async () => {
    render(<TrustedBrowsersSection />);
    fireEvent.click(
      await screen.findByRole("button", { name: /remove safari on iphone/i }),
    );
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/safari on iphone will ask/i)).toBeInTheDocument();
    expect(removeTrustedDevice).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: /^remove$/i }));
    await waitFor(() => expect(removeTrustedDevice).toHaveBeenCalledWith("d2"));
  });

  it("removes all after confirming", async () => {
    render(<TrustedBrowsersSection />);
    await screen.findByText("Chrome on Windows");
    fireEvent.click(screen.getByRole("button", { name: /^remove all$/i }));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: /^remove all$/i }));
    await waitFor(() => expect(removeAllTrustedDevices).toHaveBeenCalled());
  });

  it("explains how to trust a browser when there are none", async () => {
    (getTrustedDevices as jest.Mock).mockResolvedValue([]);
    render(<TrustedBrowsersSection />);
    expect(await screen.findByText(/no trusted browsers/i)).toBeInTheDocument();
  });
});
