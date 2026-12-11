import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { ScanBox } from "@/components/shared/ScanBox";

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return { ...actual, resolveScan: jest.fn() };
});

import { resolveScan } from "@/lib/inventory";

const RESULT = (over: Record<string, unknown> = {}) => ({
  code: "5012345678900",
  kind: "product",
  id: "v1",
  label: "Nitrile Gloves M",
  product_id: "v1",
  product_name: "Nitrile Gloves M",
  tracking: "none",
  default_code: "GLV-M",
  barcode: "5012345678900",
  archived: false,
  expiration_date: null,
  expired: false,
  ...over,
});

/** A scanner types the code then presses Enter. That is the whole protocol. */
function scan(code: string) {
  const input = screen.getByLabelText(/scan a barcode/i);
  fireEvent.change(input, { target: { value: code } });
  fireEvent.keyDown(input, { key: "Enter" });
}

beforeEach(() => {
  jest.clearAllMocks();
  (resolveScan as jest.Mock).mockResolvedValue(RESULT());
});

it("resolves on Enter and reports what happened", async () => {
  render(<ScanBox onResolved={() => "Nitrile Gloves M → 1"} />);
  scan("5012345678900");

  await waitFor(() =>
    expect(resolveScan).toHaveBeenCalledWith("5012345678900"),
  );
  expect(await screen.findByText(/→ 1/)).toBeInTheDocument();
});

it("does not fire until Enter", async () => {
  render(<ScanBox onResolved={() => "ok"} />);
  fireEvent.change(screen.getByLabelText(/scan a barcode/i), {
    target: { value: "5012345678900" },
  });

  // No timer, no debounce — a scanner finishes with Enter and nothing else.
  await new Promise((r) => setTimeout(r, 60));
  expect(resolveScan).not.toHaveBeenCalled();
});

it("clears the box so the next scan is not appended to the last", async () => {
  render(<ScanBox onResolved={() => "ok"} />);
  scan("5012345678900");

  await waitFor(() =>
    expect(screen.getByLabelText(/scan a barcode/i)).toHaveValue(""),
  );
});

it("keeps the code that failed on screen", async () => {
  (resolveScan as jest.Mock).mockRejectedValue(
    new Error("Nothing here matches 'BADCODE'."),
  );
  render(<ScanBox onResolved={() => "ok"} />);
  scan("BADCODE");

  // Half of all failures are a mis-scan, so the operator has to see what the
  // gun actually read.
  expect(await screen.findByText("BADCODE")).toBeInTheDocument();
  expect(screen.getByText(/Nothing here matches/)).toBeInTheDocument();
});

it("surfaces a refusal from the caller, not just from the lookup", async () => {
  render(
    <ScanBox
      onResolved={() => {
        throw new Error("That product is not on this transfer.");
      }}
    />,
  );
  scan("5012345678900");

  expect(
    await screen.findByText(/not on this transfer/i),
  ).toBeInTheDocument();
});

it("keeps focus after a scan, and after a failure", async () => {
  (resolveScan as jest.Mock).mockRejectedValue(new Error("nope"));
  render(<ScanBox onResolved={() => "ok"} />);
  const input = screen.getByLabelText(/scan a barcode/i);

  scan("BADCODE");
  await screen.findByText("BADCODE");

  // Losing focus here is the failure that silently swallows the next three
  // scans, because the operator is looking at the shelf, not the screen.
  await waitFor(() => expect(input).toHaveFocus());
});

it("keeps only the last few scans", async () => {
  render(<ScanBox onResolved={(r) => `hit ${r.code}`} />);
  for (const code of ["A1", "A2", "A3", "A4", "A5", "A6"]) {
    (resolveScan as jest.Mock).mockResolvedValue(RESULT({ code }));
    scan(code);
    await screen.findByText(new RegExp(`hit ${code}`));
  }

  expect(screen.queryByText(/hit A1/)).not.toBeInTheDocument();
  expect(screen.getByText(/hit A6/)).toBeInTheDocument();
});

it("offers undo only once something has been scanned", async () => {
  const onUndo = jest.fn();
  render(<ScanBox onResolved={() => "ok"} onUndo={onUndo} />);

  expect(
    screen.queryByRole("button", { name: /undo last/i }),
  ).not.toBeInTheDocument();

  scan("5012345678900");
  fireEvent.click(await screen.findByRole("button", { name: /undo last/i }));
  expect(onUndo).toHaveBeenCalled();
});

it("says nothing and does nothing on an empty scan", async () => {
  render(<ScanBox onResolved={() => "ok"} />);
  fireEvent.keyDown(screen.getByLabelText(/scan a barcode/i), { key: "Enter" });

  await new Promise((r) => setTimeout(r, 30));
  expect(resolveScan).not.toHaveBeenCalled();
});

// ── Focus belongs to whoever the operator aimed at ────────────────────────────

it("lets go of focus when the operator clicks another field", () => {
  /* The bug this closes, reported from a draft receipt: clicking Batch / Serial
     and typing put the batch number in the scan box instead. The box reclaimed
     focus on every blur, so it pulled the caret back a frame after the click
     and ate the form it sits above. */
  render(
    <>
      <ScanBox onResolved={jest.fn()} />
      <input aria-label="Batch or serial for Reagent B" />
    </>,
  );

  const scanBox = screen.getByLabelText(/scan a barcode/i);
  const lot = screen.getByLabelText(/batch or serial for reagent b/i);

  // What a click does: the other field takes focus, and the scan box is told
  // where it went.
  lot.focus();
  fireEvent.blur(scanBox, { relatedTarget: lot });

  expect(document.activeElement).toBe(lot);
});

it("takes focus back when it was lost to nothing", () => {
  // The case the reclaim was written for: a click on blank space, or a
  // re-render dropping focus mid-run. Hands-free scanning depends on it.
  render(<ScanBox onResolved={jest.fn()} />);
  const scanBox = screen.getByLabelText(/scan a barcode/i);

  scanBox.blur();
  fireEvent.blur(scanBox, { relatedTarget: null });

  expect(document.activeElement).toBe(scanBox);
});

it("does not snatch focus back a frame later", async () => {
  /* `refocus` fires twice on purpose — immediately, and again on the next
     animation frame, to survive a row re-rendering underneath it. So a guard
     covering only the synchronous call still loses the field one frame in,
     which is the version of this bug that is hardest to describe and easiest
     to ship: the caret sits in the right box just long enough to look fine. */
  render(
    <>
      <ScanBox onResolved={jest.fn()} />
      <input aria-label="Received quantity for Reagent B" />
    </>,
  );

  const scanBox = screen.getByLabelText(/scan a barcode/i);
  const qty = screen.getByLabelText(/received quantity/i);

  qty.focus();
  fireEvent.blur(scanBox, { relatedTarget: qty });
  expect(document.activeElement).toBe(qty);

  await new Promise((resolve) => requestAnimationFrame(() => resolve(null)));
  expect(document.activeElement).toBe(qty);
});

/* ── A real scanner in a real receiving run ──────────────────────────────────
 *
 * The tests above scan one code and wait. That is not how the device is used:
 * an operator working a pallet scans continuously — beep, beep, beep — and the
 * gun types the next code the moment it reads it, whether or not the last one
 * has come back from the server yet.
 *
 * Each `resolveScan` is a network round trip. Anything the gun types during it
 * has to survive.
 */

/** Hold a scan open so a second one can arrive mid-flight. */
function deferResolve() {
  let release!: (value: unknown) => void;
  const gate = new Promise((r) => {
    release = r;
  });
  (resolveScan as jest.Mock).mockImplementation(async () => {
    await gate;
    return RESULT();
  });
  return () => release(null);
}

it("does not drop the next scan while the last is still in flight", async () => {
  const release = deferResolve();
  render(<ScanBox onResolved={() => "ok"} />);

  scan("5012345678900");
  await waitFor(() => expect(resolveScan).toHaveBeenCalledTimes(1));

  // The gun fires again before the first has come back. Two boxes went past
  // the operator, so two have to be counted.
  scan("5012345678917");
  release();

  await waitFor(() => expect(resolveScan).toHaveBeenCalledTimes(2));
  expect((resolveScan as jest.Mock).mock.calls.map((c) => c[0])).toEqual([
    "5012345678900",
    "5012345678917",
  ]);
});

it("keeps taking keystrokes while a scan is resolving", async () => {
  const release = deferResolve();
  render(<ScanBox onResolved={() => "ok"} />);

  scan("5012345678900");
  await waitFor(() => expect(resolveScan).toHaveBeenCalledTimes(1));

  /* A disabled input takes no keystrokes and holds no focus, so the gun's
     next burst lands nowhere at all — silently, with the operator hearing a
     beep and assuming it counted. */
  const input = screen.getByLabelText(/scan a barcode/i) as HTMLInputElement;
  expect(input).not.toBeDisabled();
  expect(input).toHaveFocus();

  release();
});
