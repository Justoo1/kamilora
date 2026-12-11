/**
 * The Expiration Date field defaults to Order Date + the company's
 * `expiration_duration` setting, but must stay a normal, editable date
 * input — the default only applies until the user picks a value themselves.
 *
 * The Notes field follows the same "default until touched" pattern, seeded
 * from the company's Default Terms and Conditions setting.
 *
 * Checking "Study Sale" seeds the Invoice Schedule from Projects' own
 * Invoice Schedule Config, fully editable, and Save is blocked unless the
 * schedule totals exactly 100%.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { SaleOrderFormContent } from "@/app/(dashboard)/sales/components/SaleOrderFormContent";
import * as partners from "@/lib/partners";
import * as studyRadar from "@/lib/study-radar";

jest.mock("@/lib/sales", () => ({
  ...jest.requireActual("@/lib/sales"),
  createSaleOrder: jest.fn(),
}));
jest.mock("@/lib/partners", () => ({
  ...jest.requireActual("@/lib/partners"),
  getPartners: jest.fn(),
}));
jest.mock("@/lib/study-radar", () => ({
  fetchInvoiceScheduleTemplates: jest.fn(),
}));
// The editor is a contenteditable; a textarea stands in so jsdom can type —
// same stand-in used by RequestFormContent.test.tsx for the same component.
jest.mock("@/components/shared/RichTextEditor", () => ({
  RichTextEditor: ({
    value,
    onChange,
    placeholder,
    disabled,
    readOnly,
  }: {
    value: string;
    onChange: (v: string) => void;
    placeholder?: string;
    disabled?: boolean;
    readOnly?: boolean;
  }) => (
    <textarea
      aria-label="Notes"
      placeholder={placeholder}
      value={value}
      disabled={disabled}
      readOnly={readOnly}
      onChange={(e) => onChange(e.target.value)}
    />
  ),
}));

const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, back: jest.fn() }),
}));

let mockExpirationDurationDays = 90;
// The company setting itself is now rich text (HTML), stored verbatim — see
// settings/company/page.tsx's own RichTextEditor-backed field.
let mockDefaultTermsAndConditions = "<p>Payment due within 30 days.</p>";
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    decimalAccuracy: 2,
    defaultCurrency: "USD",
    get expirationDurationDays() {
      return mockExpirationDurationDays;
    },
    get defaultTermsAndConditions() {
      return mockDefaultTermsAndConditions;
    },
  }),
}));

const getPartners = partners.getPartners as jest.Mock;
const fetchInvoiceScheduleTemplates = studyRadar.fetchInvoiceScheduleTemplates as jest.Mock;

const BALANCED_TEMPLATES = [
  { id: "stage-1", code: "SIGN", name: "On Signing", percentage: "40.00", sequence: 10, status_to_invoice_at_id: null, is_default: false, is_active: true, study_type_ids: [] },
  { id: "stage-2", code: "COMPLETE", name: "On Completion", percentage: "60.00", sequence: 20, status_to_invoice_at_id: null, is_default: false, is_active: true, study_type_ids: [] },
];

beforeEach(() => {
  jest.clearAllMocks();
  mockExpirationDurationDays = 90;
  mockDefaultTermsAndConditions = "<p>Payment due within 30 days.</p>";
  getPartners.mockResolvedValue({
    items: [{ id: "partner-1", name: "Acme Pharma" }],
    total: 1,
    page: 1,
    size: 100,
    pages: 1,
  });
  fetchInvoiceScheduleTemplates.mockResolvedValue(BALANCED_TEMPLATES);
});

async function checkStudySale() {
  fireEvent.click(screen.getByRole("checkbox", { name: /study sale/i }));
  await waitFor(() => expect(screen.getByText("On Signing")).toBeInTheDocument());
}

function orderDateInput() {
  return screen.getByDisplayValue(new Date().toISOString().split("T")[0]) as HTMLInputElement;
}

function expirationDateInput(expected: string) {
  return screen.getByDisplayValue(expected) as HTMLInputElement;
}

function addDays(isoDate: string, days: number): string {
  const d = new Date(`${isoDate}T00:00:00`);
  d.setDate(d.getDate() + days);
  return d.toISOString().split("T")[0];
}

describe("SaleOrderFormContent — default Expiration Date", () => {
  it("defaults Expiration Date to Order Date + expiration_duration", async () => {
    render(<SaleOrderFormContent />);
    const today = new Date().toISOString().split("T")[0];
    await waitFor(() =>
      expect(expirationDateInput(addDays(today, 90))).toBeInTheDocument()
    );
  });

  it("recomputes the default when Order Date changes, if untouched", async () => {
    render(<SaleOrderFormContent />);
    const today = new Date().toISOString().split("T")[0];
    await waitFor(() => expect(expirationDateInput(addDays(today, 90))).toBeInTheDocument());

    fireEvent.change(orderDateInput(), { target: { value: "2026-02-01" } });
    await waitFor(() =>
      expect(expirationDateInput(addDays("2026-02-01", 90))).toBeInTheDocument()
    );
  });

  it("stops recomputing once the user edits Expiration Date directly", async () => {
    render(<SaleOrderFormContent />);
    const today = new Date().toISOString().split("T")[0];
    await waitFor(() => expect(expirationDateInput(addDays(today, 90))).toBeInTheDocument());

    fireEvent.change(expirationDateInput(addDays(today, 90)), {
      target: { value: "2026-03-15" },
    });
    expect(screen.getByDisplayValue("2026-03-15")).toBeInTheDocument();

    fireEvent.change(orderDateInput(), { target: { value: "2026-02-01" } });
    // Still the user's manual value — not recomputed from the new order date.
    expect(screen.getByDisplayValue("2026-03-15")).toBeInTheDocument();
  });

  it("remains an ordinary editable date input, not readonly or disabled", async () => {
    render(<SaleOrderFormContent />);
    const today = new Date().toISOString().split("T")[0];
    await waitFor(() => {
      const input = expirationDateInput(addDays(today, 90));
      expect(input).not.toHaveAttribute("readonly");
      expect(input).not.toBeDisabled();
    });
  });
});

describe("SaleOrderFormContent — default Notes", () => {
  // The company's Default Terms and Conditions setting is itself rich text
  // (HTML) now, so it seeds the Notes editor verbatim — no conversion step.
  const DEFAULT_NOTE_HTML = "<p>Payment due within 30 days.</p>";

  it("defaults Notes to the company's Default Terms and Conditions", async () => {
    render(<SaleOrderFormContent />);
    await waitFor(() =>
      expect(screen.getByDisplayValue(DEFAULT_NOTE_HTML)).toBeInTheDocument()
    );
  });

  it("remains an ordinary editable rich-text field, not readonly or disabled", async () => {
    render(<SaleOrderFormContent />);
    await waitFor(() => {
      const editor = screen.getByDisplayValue(DEFAULT_NOTE_HTML);
      expect(editor).not.toHaveAttribute("readonly");
      expect(editor).not.toBeDisabled();
    });
  });

  it("lets the user override the default, and the override sticks", async () => {
    render(<SaleOrderFormContent />);
    await waitFor(() =>
      expect(screen.getByDisplayValue(DEFAULT_NOTE_HTML)).toBeInTheDocument()
    );
    const editor = screen.getByDisplayValue(DEFAULT_NOTE_HTML);
    fireEvent.change(editor, { target: { value: "<p>Custom note for this order.</p>" } });
    expect(
      screen.getByDisplayValue("<p>Custom note for this order.</p>")
    ).toBeInTheDocument();
  });

  it("renders an empty Notes field when no default is configured", async () => {
    mockDefaultTermsAndConditions = "";
    render(<SaleOrderFormContent />);
    await waitFor(() =>
      expect(
        screen.getByPlaceholderText("Internal notes or terms…")
      ).toBeInTheDocument()
    );
    expect(
      screen.getByPlaceholderText("Internal notes or terms…")
    ).toHaveValue("");
  });
});

describe("SaleOrderFormContent — default Invoice Schedule", () => {
  it("is hidden until Study Sale is checked", async () => {
    render(<SaleOrderFormContent />);
    await waitFor(() => expect(screen.getByText("General Information")).toBeInTheDocument());
    expect(screen.queryByText("Invoice Schedule")).not.toBeInTheDocument();
    expect(fetchInvoiceScheduleTemplates).not.toHaveBeenCalled();
  });

  it("seeds the schedule from Projects' Invoice Schedule Config, totalling 100%", async () => {
    render(<SaleOrderFormContent />);
    await checkStudySale();
    expect(screen.getByText("On Completion")).toBeInTheDocument();
    expect(screen.getByText("The billing stages add up to 100%.")).toBeInTheDocument();
    expect(screen.getByText("Total: 100.00%")).toBeInTheDocument();
  });

  it("keeps Save enabled when the seeded schedule already totals 100%", async () => {
    render(<SaleOrderFormContent />);
    await checkStudySale();
    expect(screen.getByRole("button", { name: /^save$/i })).not.toBeDisabled();
  });

  it("the schedule lines stay plain, editable percentage inputs", async () => {
    render(<SaleOrderFormContent />);
    await checkStudySale();
    const signingPct = screen.getByDisplayValue("40.00") as HTMLInputElement;
    expect(signingPct).not.toHaveAttribute("readonly");
    expect(signingPct).not.toBeDisabled();

    fireEvent.change(signingPct, { target: { value: "50" } });
    expect(screen.getByText("Exceeds 100% by 10.00% — reduce a line.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^save$/i })).toBeDisabled();
  });

  it("blocks Save and shows a shortfall message when a line is removed", async () => {
    render(<SaleOrderFormContent />);
    await checkStudySale();
    fireEvent.click(screen.getByRole("button", { name: /remove on completion/i }));
    expect(
      screen.getByText("60.00% remaining — add more or adjust the lines.")
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^save$/i })).toBeDisabled();
  });

  it("lets the user add a stage back from the picker", async () => {
    render(<SaleOrderFormContent />);
    await checkStudySale();
    fireEvent.click(screen.getByRole("button", { name: /remove on completion/i }));
    expect(screen.queryByText("On Completion")).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("Add a billing stage…"));
    fireEvent.mouseDown(screen.getByText("On Completion"));

    await waitFor(() => expect(screen.getByDisplayValue("60.00")).toBeInTheDocument());
    expect(screen.getByText("The billing stages add up to 100%.")).toBeInTheDocument();
  });

  it("does not block Save when the config can't be loaded — schedule can be added later", async () => {
    fetchInvoiceScheduleTemplates.mockRejectedValue(new Error("403"));
    render(<SaleOrderFormContent />);
    await checkStudySaleWithNoTemplates();
    expect(screen.getByRole("button", { name: /^save$/i })).not.toBeDisabled();
  });
});

async function checkStudySaleWithNoTemplates() {
  fireEvent.click(screen.getByRole("checkbox", { name: /study sale/i }));
  await waitFor(() =>
    expect(
      screen.getByText("Couldn't load the default schedule from Projects. You can still add one after saving.")
    ).toBeInTheDocument()
  );
}
