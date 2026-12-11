import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ProductImportContent } from "@/app/(dashboard)/products/components/ProductImportContent";

/**
 * Bulk product import, on screen: template, file, preview, import.
 *
 * The server does the checking (pinned in `test_bulk_import.py`); the screen
 * has to show the preview faithfully and only import on the last button.
 */

jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  usePathname: jest.fn(() => "/products/import"),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock("@/lib/products", () => {
  const actual = jest.requireActual("@/lib/products");
  return {
    ...actual,
    fetchProductImportTemplate: jest.fn(),
    previewProductImport: jest.fn(),
    importProducts: jest.fn(),
  };
});

import {
  fetchProductImportTemplate,
  importProducts,
  previewProductImport,
} from "@/lib/products";

const row = (over: Record<string, unknown>) => ({
  row: 2,
  action: "create",
  name: "Nitrile Gloves M",
  default_code: "GLV-M",
  category: "Default / PPE",
  messages: [],
  product_id: null,
  ...over,
});

const PREVIEW = {
  imported: false,
  total_rows: 4,
  to_create: 2,
  to_skip: 1,
  errors: 1,
  unknown_categories: ["Reagents"],
  ignored_columns: ["Colour"],
  rows: [
    row({}),
    row({ row: 3, name: "Tris Buffer", default_code: "TRS", category: "Default", messages: ["Category “Reagents” not found — goes into Default."] }),
    row({ row: 4, action: "skip", name: "Old one", default_code: "OLD", messages: ["Internal Reference OLD already exists."] }),
    row({ row: 5, action: "error", name: "Broken", default_code: null, messages: ["Unit of Measure: “Crates” is not a unit here."] }),
  ],
};

const file = new File(["x"], "products.xlsx", {
  type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
});

beforeEach(() => {
  jest.clearAllMocks();
  (previewProductImport as jest.Mock).mockResolvedValue(PREVIEW);
  global.URL.createObjectURL = jest.fn(() => "blob:x");
  global.URL.revokeObjectURL = jest.fn();
});

async function chooseAndCheck() {
  render(<ProductImportContent />);
  fireEvent.change(screen.getByLabelText("Product file"), {
    target: { files: [file] },
  });
  fireEvent.click(screen.getByRole("button", { name: /check file/i }));
  await screen.findByText("Will be created");
}

it("downloads the template", async () => {
  (fetchProductImportTemplate as jest.Mock).mockResolvedValue(new Blob(["xlsx"]));
  render(<ProductImportContent />);

  fireEvent.click(screen.getByRole("button", { name: /download template/i }));

  await waitFor(() => expect(fetchProductImportTemplate).toHaveBeenCalled());
  expect(URL.createObjectURL).toHaveBeenCalled();
});

it("checks the file first and shows what the import would do", async () => {
  await chooseAndCheck();

  expect(previewProductImport).toHaveBeenCalledWith(file);
  expect(importProducts).not.toHaveBeenCalled();
  expect(
    screen.getByText(/1 category was not found, so those products go into default: reagents/i),
  ).toBeInTheDocument();
  expect(screen.getByText(/not recognised, so ignored: colour/i)).toBeInTheDocument();
  // Opens on the rows that need attention.
  expect(screen.getByRole("tab", { name: /errors/i })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByText(/“Crates” is not a unit here/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Import 2 products" })).toBeEnabled();
});

it("shows the skipped rows and why", async () => {
  await chooseAndCheck();

  fireEvent.click(screen.getByRole("tab", { name: /will be skipped/i }));

  expect(screen.getByText("Internal Reference OLD already exists.")).toBeInTheDocument();
});

it("imports the good rows and links to what it made", async () => {
  (importProducts as jest.Mock).mockResolvedValue({
    ...PREVIEW,
    imported: true,
    rows: PREVIEW.rows.map((r, i) =>
      r.action === "create" ? { ...r, product_id: `t${i}` } : r,
    ),
  });
  await chooseAndCheck();

  fireEvent.click(screen.getByRole("button", { name: "Import 2 products" }));

  expect(await screen.findByText(/2 products imported/i)).toBeInTheDocument();
  expect(importProducts).toHaveBeenCalledWith(file);
  fireEvent.click(screen.getByRole("tab", { name: /^imported/i }));
  const table = screen.getByRole("table");
  expect(within(table).getByRole("link", { name: "Nitrile Gloves M" })).toHaveAttribute(
    "href",
    "/products/t0",
  );
  expect(screen.getByRole("link", { name: /view products/i })).toHaveAttribute(
    "href",
    "/products",
  );
});

it("will not import a file with nothing to create", async () => {
  (previewProductImport as jest.Mock).mockResolvedValue({
    ...PREVIEW,
    to_create: 0,
    rows: PREVIEW.rows.filter((r) => r.action !== "create"),
  });
  await chooseAndCheck();

  expect(screen.getByRole("button", { name: "Import 0 products" })).toBeDisabled();
});

it("says why a file could not be read", async () => {
  (previewProductImport as jest.Mock).mockRejectedValue(
    new Error("The first row must be the column headings, with at least a Name column."),
  );
  render(<ProductImportContent />);
  fireEvent.change(screen.getByLabelText("Product file"), {
    target: { files: [file] },
  });

  fireEvent.click(screen.getByRole("button", { name: /check file/i }));

  expect(await screen.findByText(/at least a Name column/)).toBeInTheDocument();
});
