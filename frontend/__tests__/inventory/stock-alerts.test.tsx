/**
 * Running low (Nii, 2026-10-20: "a toast for the inventory when a particular
 * stock has reached a minimum or a stock is running out").
 *
 * Right after stock leaves a shelf the screen asks which of the products moved
 * are now short, and toasts each: what, where, how many — with the way to the
 * reordering rules. The toast stays up longer than a "Saved".
 */

import { act, render, screen } from "@/test-utils";
import { Toaster } from "@/components/shared/Toaster";

jest.mock("@/lib/api-client", () => {
  const actual = jest.requireActual("@/lib/api-client");
  return { ...actual, apiClient: { ...actual.apiClient, get: jest.fn() } };
});

import { apiClient } from "@/lib/api-client";
import { toast } from "@/lib/toast";
import { announceStockAlerts, stockAlertMessage, type StockAlert } from "@/lib/inventory";

const get = apiClient.get as jest.Mock;

const BELOW: StockAlert = {
  kind: "below_minimum",
  product_id: "v1",
  product_name: "Nitrile Gloves M",
  location_name: "WH/Stock",
  on_hand: "150.000000",
  min_qty: "200.000000",
};
const OUT: StockAlert = {
  kind: "out_of_stock",
  product_id: "v2",
  product_name: "Fetal Bovine Serum 500 mL",
  location_name: null,
  on_hand: "0.000000",
  min_qty: null,
};

beforeEach(() => {
  jest.clearAllMocks();
  jest.useRealTimers();
});

it("says what, where and how many", () => {
  expect(stockAlertMessage(BELOW)).toBe(
    "Nitrile Gloves M is below its minimum at WH/Stock: 150 on hand, minimum 200.",
  );
  expect(stockAlertMessage(OUT)).toBe("Fetal Bovine Serum 500 mL is out of stock.");
});

it("asks about the products moved, once each", async () => {
  get.mockResolvedValue([]);
  await announceStockAlerts(["v1", "v1", null, "v2"]);
  expect(get).toHaveBeenCalledWith("/inventory/stock-alerts?product_id=v1&product_id=v2");
});

it("toasts each, with the way to the reordering rules", async () => {
  get.mockResolvedValue([BELOW, OUT]);
  render(<Toaster />);

  await act(async () => {
    await announceStockAlerts(["v1", "v2"]);
  });

  expect(screen.getByText(stockAlertMessage(BELOW))).toBeInTheDocument();
  expect(screen.getByText(stockAlertMessage(OUT))).toBeInTheDocument();
  const links = screen.getAllByRole("link", { name: "Reordering Rules" });
  expect(links[0]).toHaveAttribute("href", "/inventory/reorder-rules?below=1");
});

it("reads as one line when many run low at once", async () => {
  get.mockResolvedValue([BELOW, OUT, { ...OUT, product_id: "v3", product_name: "Tips" }]);
  render(<Toaster />);

  await act(async () => {
    await announceStockAlerts(["v1", "v2", "v3"]);
  });

  expect(
    screen.getByText(
      "3 products are running low: Nitrile Gloves M, Fetal Bovine Serum 500 mL and more.",
    ),
  ).toBeInTheDocument();
  expect(screen.queryByText(stockAlertMessage(BELOW))).not.toBeInTheDocument();
});

it("stays up longer than a Saved", async () => {
  jest.useFakeTimers();
  get.mockResolvedValue([BELOW]);
  render(<Toaster />);

  await act(async () => {
    await announceStockAlerts(["v1"]);
  });
  act(() => {
    jest.advanceTimersByTime(5000);
  });
  // A "Saved" is gone after three seconds; this one is still there.
  expect(screen.getByText(stockAlertMessage(BELOW))).toBeInTheDocument();
  act(() => {
    jest.advanceTimersByTime(6000);
  });
  expect(screen.queryByText(stockAlertMessage(BELOW))).not.toBeInTheDocument();
});

it("says nothing when nothing is short, or when the question fails", async () => {
  render(<Toaster />);
  get.mockResolvedValueOnce([]);
  await act(async () => {
    await announceStockAlerts(["v1"]);
  });
  get.mockRejectedValueOnce(new Error("offline"));
  await act(async () => {
    await announceStockAlerts(["v1"]);
  });
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("sits at the top, apart from the Saved toasts at the bottom", async () => {
  /* Nii, 2026-10-21: "The toast of the short stock should be at the top
     instead of bottom, we need the user to see it." */
  get.mockResolvedValue([BELOW]);
  render(<Toaster />);

  await act(async () => {
    toast("Saved");
    await announceStockAlerts(["v1"]);
  });

  const top = screen.getByRole("alert");
  expect(top).toHaveClass("top-16");
  expect(top).toHaveTextContent(stockAlertMessage(BELOW));
  expect(top).not.toHaveTextContent("Saved");
  const bottom = screen.getByRole("status");
  expect(bottom).toHaveClass("bottom-4");
  expect(bottom).toHaveTextContent("Saved");
});
