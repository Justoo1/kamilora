/**
 * The approval that asks when the shelf is short (Nii, 2026-10-21): "the
 * buttons should be just two, issue (n) only and issue (n), rfq (n). if user
 * wants to cancel, they will use the X button … The modal too should be
 * educative enough to tell the user what they are about to do or could do."
 * Then: what a choice does "must be a tooltip", and the button says what it
 * does, "Create Rfq for 10 … short and concise".
 */

import { act, fireEvent, render, screen, within } from "@/test-utils";
import { StockShortDialog, stockShortFrom } from "@/app/(dashboard)/supply/components/StockShortDialog";
import { ApiError } from "@/lib/api-client";
import type { StockShort } from "@/lib/supply-ordering";

// The tooltip measures its trigger; jsdom has no ResizeObserver.
beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const GLOVES: StockShort = {
  name: "IR00001",
  held: "3",
  quantity: "10",
  can_order: true,
  product_name: "Nitrile gloves",
  vendor_name: "VWR",
};
const ETHANOL: StockShort = {
  name: "IR00002",
  held: "0",
  quantity: "4",
  can_order: true,
  product_name: "Ethanol 70%",
  vendor_name: "Fisher",
};

function open(items: StockShort[], { canOrder = true, pending = null as "order" | "stock_only" | null } = {}) {
  const onChoose = jest.fn();
  const onCancel = jest.fn();
  render(
    <StockShortDialog items={items} canOrder={canOrder} pending={pending} onChoose={onChoose} onCancel={onCancel} />,
  );
  return { dialog: screen.getByRole("dialog"), onChoose, onCancel };
}

/** Every button but the X. */
function choices(dialog: HTMLElement) {
  return within(dialog)
    .getAllByRole("button")
    .filter((b) => b.getAttribute("aria-label") !== "Close")
    .map((b) => b.textContent);
}

/** What the button's tooltip says, once it has focus. */
async function tipOf(dialog: HTMLElement, name: string) {
  act(() => within(dialog).getByRole("button", { name }).focus());
  return (await screen.findByRole("tooltip")).textContent;
}

it("offers two choices that say what they do", () => {
  const { dialog, onChoose } = open([GLOVES]);
  expect(within(dialog).getByText("Only 3 of 10 in stock")).toBeInTheDocument();
  expect(choices(dialog)).toEqual(["Issue 3 only", "Issue 3, create RFQ for 7"]);
  expect(dialog).toHaveTextContent("Closing this changes nothing — IR00001 stays as it is.");

  fireEvent.click(within(dialog).getByRole("button", { name: "Issue 3, create RFQ for 7" }));
  expect(onChoose).toHaveBeenLastCalledWith("order");
  fireEvent.click(within(dialog).getByRole("button", { name: "Issue 3 only" }));
  expect(onChoose).toHaveBeenLastCalledWith("stock_only");
});

it("says what a choice does in its tooltip, not on the dialog", async () => {
  const { dialog } = open([GLOVES]);
  expect(dialog).not.toHaveTextContent("draft RFQ");
  expect(await tipOf(dialog, "Issue 3, create RFQ for 7")).toBe(
    "Holds 3 for IR00001 and puts the other 7 on a draft RFQ to VWR.",
  );
});

it("tells what Issue only does", async () => {
  const { dialog } = open([GLOVES]);
  expect(await tipOf(dialog, "Issue 3 only")).toBe(
    "Holds 3 and buys nothing. IR00001 is done once they are handed over.",
  );
});

it("shows the figures: asked for, on the shelf, short", () => {
  const { dialog } = open([GLOVES]);
  const [head, row] = within(dialog).getAllByRole("row");
  expect(within(head).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
    "Product",
    "Asked for",
    "On the shelf",
    "Short",
  ]);
  expect(within(row).getAllByRole("cell").map((c) => c.textContent)).toEqual(["Nitrile gloves", "10", "3", "7"]);
});

it("backs out with the X, and has no Cancel", () => {
  const { dialog, onCancel, onChoose } = open([GLOVES]);
  expect(within(dialog).queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
  expect(onCancel).toHaveBeenCalledTimes(1);
  expect(onChoose).not.toHaveBeenCalled();
});

it("with nothing on the shelf, offers only the RFQ", async () => {
  const { dialog } = open([ETHANOL]);
  expect(within(dialog).getByText("None of 4 in stock")).toBeInTheDocument();
  expect(choices(dialog)).toEqual(["Create RFQ for 4"]);
  expect(dialog).toHaveTextContent("Nothing is on the shelf for IR00002, so all of it has to be bought.");
  expect(await tipOf(dialog, "Create RFQ for 4")).toBe("Approves IR00002 and puts 4 on a draft RFQ to Fisher.");
});

it("for an approver who does not order, offers the issue and says who can buy", () => {
  const { dialog } = open([GLOVES], { canOrder: false });
  expect(choices(dialog)).toEqual(["Issue 3 only"]);
  expect(dialog).toHaveTextContent("Only an approver who places orders can buy the rest.");
});

it("for several, lists each request and answers them all at once", async () => {
  const { dialog, onChoose } = open([GLOVES, ETHANOL]);
  expect(within(dialog).getByText("2 requests are short of stock")).toBeInTheDocument();
  const rows = within(dialog).getAllByRole("row").slice(1);
  expect(rows.map((r) => within(r).getAllByRole("cell").map((c) => c.textContent))).toEqual([
    ["IR00001", "Nitrile gloves", "10", "3", "7"],
    ["IR00002", "Ethanol 70%", "4", "0", "4"],
  ]);
  expect(choices(dialog)).toEqual(["Issue stock only", "Issue stock, create RFQs for the rest"]);
  expect(dialog).toHaveTextContent("Closing this changes nothing — the requests stay as they are.");
  expect(await tipOf(dialog, "Issue stock only")).toContain("A request with nothing on the shelf stays as it is.");
  fireEvent.click(within(dialog).getByRole("button", { name: "Issue stock, create RFQs for the rest" }));
  expect(onChoose).toHaveBeenLastCalledWith("order");
});

it("for several with nothing on any shelf, offers RFQs for all", () => {
  const { dialog, onChoose } = open([ETHANOL, { ...ETHANOL, name: "IR00003", quantity: "5" }]);
  expect(choices(dialog)).toEqual(["Create RFQs for all"]);
  expect(dialog).toHaveTextContent("Nothing is on the shelf for any of these, so all of it has to be bought.");
  fireEvent.click(within(dialog).getByRole("button", { name: "Create RFQs for all" }));
  expect(onChoose).toHaveBeenLastCalledWith("order");
});

it("holds both choices while one is being made", () => {
  const { dialog } = open([GLOVES], { pending: "order" });
  for (const name of ["Issue 3 only", "Issue 3, create RFQ for 7"]) {
    expect(within(dialog).getByRole("button", { name })).toBeDisabled();
  }
});

it("reads the names off the refusal", () => {
  const err = new ApiError("Short of stock.", 409, "stock_short", {
    name: "IR00001",
    held: "3",
    quantity: "10",
    can_order: false,
    product_name: "Nitrile gloves",
    vendor_name: "VWR",
  });
  expect(stockShortFrom(err)).toEqual({ ...GLOVES, can_order: false });
  expect(stockShortFrom(new ApiError("Nope.", 409, "other", {}))).toBeNull();
});
