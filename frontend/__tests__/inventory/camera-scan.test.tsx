import { render, screen, fireEvent, waitFor, act } from "@/test-utils";
import { useEffect } from "react";
import { ScanBox } from "@/components/shared/ScanBox";
import { useBarcodeDetector } from "@/hooks/use-barcode-detector";

/**
 * The camera path (NAP-190).
 *
 * The load-bearing behaviour is what happens where `BarcodeDetector` is
 * MISSING — iOS Safari, and any page served over plain HTTP, where the API
 * needs a secure context. No button at all, rather than one that fails when
 * pressed.
 */

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return { ...actual, resolveScan: jest.fn() };
});

import { resolveScan } from "@/lib/inventory";

const PRODUCT = {
  code: "VRN-1",
  kind: "product",
  id: "v1",
  label: "Varnish",
  product_id: "v1",
  product_tmpl_id: "t1",
  product_name: "Varnish",
  tracking: "none",
  archived: false,
};

/** A stand-in for the browser API, plus the camera it needs. */
function installDetector({
  reads = ["VRN-1"],
  getUserMedia,
}: {
  reads?: string[];
  getUserMedia?: jest.Mock;
} = {}) {
  const stop = jest.fn();
  const tracks = [{ stop }];
  const media =
    getUserMedia ?? jest.fn().mockResolvedValue({ getTracks: () => tracks });

  (window as unknown as Record<string, unknown>).BarcodeDetector = class {
    async detect() {
      const next = reads.shift();
      return next ? [{ rawValue: next }] : [];
    }
  };
  Object.defineProperty(navigator, "mediaDevices", {
    value: { getUserMedia: media },
    configurable: true,
    writable: true,
  });

  // jsdom has no real video pipeline.
  window.HTMLMediaElement.prototype.play = jest.fn().mockResolvedValue(
    undefined,
  );

  return { stop, media };
}

function removeDetector() {
  delete (window as unknown as Record<string, unknown>).BarcodeDetector;
}

/** The hook decodes on animation frames; jsdom fires them on a timer. */
async function letItDecode() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 60));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  (resolveScan as jest.Mock).mockResolvedValue(PRODUCT);
});

afterEach(() => {
  removeDetector();
});

const renderBox = (onResolved = jest.fn().mockResolvedValue("added")) => {
  render(<ScanBox onResolved={onResolved} />);
  return onResolved;
};

// ── Feature detection ────────────────────────────────────────────────────────

it("shows no camera button where BarcodeDetector is missing", async () => {
  removeDetector();
  renderBox();

  // Not disabled, not hidden behind an error — absent. A greyed control with
  // an unexplained failure is worse than no control.
  await waitFor(() =>
    expect(screen.getByLabelText("Scan a barcode")).toBeInTheDocument(),
  );
  expect(
    screen.queryByRole("button", { name: /camera/i }),
  ).not.toBeInTheDocument();
});

it("shows no camera button where the API exists but there is no camera API", async () => {
  installDetector();
  Object.defineProperty(navigator, "mediaDevices", {
    value: undefined,
    configurable: true,
    writable: true,
  });
  renderBox();

  await waitFor(() =>
    expect(screen.getByLabelText("Scan a barcode")).toBeInTheDocument(),
  );
  expect(
    screen.queryByRole("button", { name: /camera/i }),
  ).not.toBeInTheDocument();
});

it("shows the camera button where the browser really has it", async () => {
  installDetector();
  renderBox();

  expect(
    await screen.findByRole("button", { name: /camera/i }),
  ).toBeInTheDocument();
});

// ── The keyboard path is untouched ───────────────────────────────────────────

it("still scans from the keyboard with the camera available", async () => {
  installDetector();
  const onResolved = renderBox();

  const input = await screen.findByLabelText("Scan a barcode");
  fireEvent.change(input, { target: { value: "VRN-1" } });
  fireEvent.keyDown(input, { key: "Enter" });

  await waitFor(() => expect(resolveScan).toHaveBeenCalledWith("VRN-1"));
  expect(onResolved).toHaveBeenCalled();
});

// ── Reading a code ───────────────────────────────────────────────────────────

it("resolves a code read by the camera through the same path as the keyboard", async () => {
  installDetector({ reads: ["VRN-1"] });
  const onResolved = renderBox();

  fireEvent.click(await screen.findByRole("button", { name: /camera/i }));
  await letItDecode();

  await waitFor(() => expect(resolveScan).toHaveBeenCalledWith("VRN-1"));
  expect(onResolved).toHaveBeenCalledWith(
    expect.objectContaining({ label: "Varnish" }),
  );
});

it("closes the sheet on a read, so one label cannot fire six times", async () => {
  // Every frame reads the same code — a loop left running would submit it
  // repeatedly while the caller is still saving.
  installDetector({ reads: ["VRN-1", "VRN-1", "VRN-1", "VRN-1"] });
  renderBox();

  fireEvent.click(await screen.findByRole("button", { name: /camera/i }));
  await letItDecode();
  await letItDecode();

  expect(resolveScan).toHaveBeenCalledTimes(1);
  expect(
    screen.queryByRole("button", { name: /close the camera/i }),
  ).not.toBeInTheDocument();
});

it("releases the camera on a read without waiting to be unmounted", async () => {
  // ScanBox happens to close the sheet, which unmounts the hook and stops the
  // stream that way. The hook must not lean on that: a caller that stays open
  // would leave the camera light on with nothing being scanned.
  const seen: string[] = [];
  const { stop } = installDetector({ reads: ["VRN-1", "VRN-1", "VRN-1"] });

  function Harness() {
    const { videoRef, start } = useBarcodeDetector({
      onDetected: (code) => seen.push(code),
    });
    useEffect(() => {
      void start();
    }, [start]);
    return <video ref={videoRef} />;
  }

  render(<Harness />);
  await letItDecode();
  await letItDecode();

  expect(seen).toEqual(["VRN-1"]);
  // Still mounted, so nothing has cleaned up for it.
  expect(stop).toHaveBeenCalled();
});

// ── Stopping the stream ──────────────────────────────────────────────────────

it("stops every track when the sheet is closed", async () => {
  const { stop } = installDetector({ reads: [] });
  renderBox();

  fireEvent.click(await screen.findByRole("button", { name: /camera/i }));
  await letItDecode();
  fireEvent.click(screen.getByRole("button", { name: /close the camera/i }));

  // Leaving one open leaves the camera light on, which reads as the app
  // watching the room.
  await waitFor(() => expect(stop).toHaveBeenCalled());
});

it("stops the stream when a read closes the sheet", async () => {
  const { stop } = installDetector({ reads: ["VRN-1"] });
  renderBox();

  fireEvent.click(await screen.findByRole("button", { name: /camera/i }));
  await letItDecode();

  await waitFor(() => expect(stop).toHaveBeenCalled());
});

it("stops the stream when the tab is backgrounded", async () => {
  const { stop } = installDetector({ reads: [] });
  renderBox();

  fireEvent.click(await screen.findByRole("button", { name: /camera/i }));
  await letItDecode();

  Object.defineProperty(document, "visibilityState", {
    value: "hidden",
    configurable: true,
  });
  fireEvent(document, new Event("visibilitychange"));

  await waitFor(() => expect(stop).toHaveBeenCalled());
  Object.defineProperty(document, "visibilityState", {
    value: "visible",
    configurable: true,
  });
});

// ── Permission ───────────────────────────────────────────────────────────────

it("explains a denied permission instead of showing the raw error", async () => {
  installDetector({
    getUserMedia: jest
      .fn()
      .mockRejectedValue(new DOMException("nope", "NotAllowedError")),
  });
  renderBox();

  fireEvent.click(await screen.findByRole("button", { name: /camera/i }));

  // The fix is in the browser, not the app, so the message has to say where
  // to go. "NotAllowedError" tells an operator nothing.
  expect(await screen.findByText(/allow it for this site/i)).toBeInTheDocument();
});

it("says so plainly when there is no camera on the device", async () => {
  installDetector({
    getUserMedia: jest
      .fn()
      .mockRejectedValue(new DOMException("none", "NotFoundError")),
  });
  renderBox();

  fireEvent.click(await screen.findByRole("button", { name: /camera/i }));

  expect(await screen.findByText(/no camera was found/i)).toBeInTheDocument();
});
