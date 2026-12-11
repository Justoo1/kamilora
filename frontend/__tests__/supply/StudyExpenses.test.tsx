/**
 * Study expenses: the list keeps spend apart from what is pending, and the
 * detail shows the category split and the requests behind the figures.
 */

import { render, screen, within } from "@/test-utils";
import { StudyExpensesContent } from "@/app/(dashboard)/supply/components/StudyExpensesContent";
import { StudyExpenseDetailContent } from "@/app/(dashboard)/supply/components/StudyExpenseDetailContent";
import * as supply from "@/lib/supply-ordering";

jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchStudyExpenses: jest.fn(),
  fetchStudyExpenseDetail: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/supply/studies",
  useSearchParams: () => new URLSearchParams(),
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    decimalAccuracy: 2,
    defaultCurrency: "USD",
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));

const fetchStudyExpenses = supply.fetchStudyExpenses as jest.Mock;
const fetchStudyExpenseDetail = supply.fetchStudyExpenseDetail as jest.Mock;

const SUMMARY: supply.StudyExpenseSummary = {
  study_id: "s1",
  study_number: "S00123",
  study_title: "Rat toxicology, 28 day",
  study_state: "in_life",
  request_count: 3,
  requested: "50.00",
  committed: "30.00",
  ordered: "125.00",
  invoiced: "100.00",
  variance: "25.00",
  from_stock: "0",
};

describe("Study expenses — from stock", () => {
  it("adds a From stock column only once a study has taken something off the shelf", async () => {
    fetchStudyExpenses.mockResolvedValue({ items: [SUMMARY], total: 1, page: 1, size: 25, pages: 1 });
    const { unmount } = render(<StudyExpensesContent />);
    await screen.findByText("S00123");
    expect(screen.queryByText("From stock")).not.toBeInTheDocument();
    unmount();

    fetchStudyExpenses.mockResolvedValue({
      items: [{ ...SUMMARY, from_stock: "37.50" }],
      total: 1,
      page: 1,
      size: 25,
      pages: 1,
    });
    render(<StudyExpensesContent />);
    const row = (await screen.findByText("S00123")).closest("tr")!;
    expect(screen.getByText("From stock")).toBeInTheDocument();
    expect(within(row).getByText("$37.50")).toBeInTheDocument();
  });
});

describe("Study expenses", () => {
  it("lists each study with requested, committed, ordered, invoiced and variance", async () => {
    fetchStudyExpenses.mockResolvedValue({ items: [SUMMARY], total: 1, page: 1, size: 25, pages: 1 });
    render(<StudyExpensesContent />);
    const row = (await screen.findByText("S00123")).closest("tr")!;
    expect(within(row).getByText("Rat toxicology, 28 day")).toBeInTheDocument();
    expect(within(row).getByText("$50.00")).toBeInTheDocument();
    expect(within(row).getByText("$30.00")).toBeInTheDocument();
    expect(within(row).getByText("$125.00")).toBeInTheDocument();
    expect(within(row).getByText("$100.00")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "S00123" })).toHaveAttribute("href", "/supply/studies/s1");
  });

  it("shows the category split and the requests behind one study", async () => {
    fetchStudyExpenseDetail.mockResolvedValue({
      ...SUMMARY,
      by_category: [
        { category: "Animals", request_count: 1, requested: "0", committed: "0", ordered: "400.00", invoiced: "0", variance: "400.00" },
        { category: "Consumables", request_count: 2, requested: "50.00", committed: "30.00", ordered: "0", invoiced: "0", variance: "0" },
      ],
      lines: [
        {
          request_id: "r9",
          name: "IR00009",
          state: "ordered",
          state_label: "Ordered",
          product_name: "Sprague-Dawley rat",
          category: "Animals",
          quantity: "5",
          unit_price: "80.00",
          amount: "400.00",
          purchase_order_id: "po1",
          purchase_order_name: "PO00042",
          purchase_order_state: "purchase",
          invoiced: "0",
          requester_name: "Dwight Anderson",
          date_needed: "2026-10-20",
        },
      ],
    });
    render(<StudyExpenseDetailContent studyId="s1" />);
    expect(await screen.findAllByText("Animals")).toHaveLength(2);
    expect(screen.getByText("Consumables")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "IR00009" })).toHaveAttribute("href", "/supply/requests/r9");
    expect(screen.getByRole("link", { name: "PO00042" })).toHaveAttribute("href", "/purchase/orders/po1");
    expect(screen.getByRole("link", { name: /Rat toxicology, 28 day/ })).toHaveAttribute(
      "href",
      "/study-radar/studies/s1",
    );
  });
});
