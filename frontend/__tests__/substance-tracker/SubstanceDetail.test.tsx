/**
 * The substance detail page's Details/Storage panel.
 *
 * Before this panel existed, none of a substance's stored fields (client,
 * manufacturer, storage, fate, etc.) were shown or editable anywhere in the
 * app — the detail page was custody/balance only. This pins the editing
 * flow: a field change dirties the page, Save sends only what changed plus
 * `expected_version`, and the dirty flag clears once it lands.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import SubstanceDetailPage from "@/app/(dashboard)/substance-tracker/substances/[id]/page";
import * as api from "@/lib/substance-tracker";
import * as partners from "@/lib/partners";
import { makeFullSubstance } from "@/test-fixtures/substance-tracker";

jest.mock("@/lib/substance-tracker", () => ({
  ...jest.requireActual("@/lib/substance-tracker"),
  fetchSubstance: jest.fn(),
  fetchCustodyRecords: jest.fn(),
  fetchSubstanceLabel: jest.fn(),
  fetchSubstanceLabelBlob: jest.fn(),
  updateSubstance: jest.fn(),
  archiveSubstance: jest.fn(),
  unarchiveSubstance: jest.fn(),
  fetchReferenceValues: jest.fn(),
}));

jest.mock("@/lib/partners", () => ({
  ...jest.requireActual("@/lib/partners"),
  getPartners: jest.fn(),
  getPartner: jest.fn(),
}));

jest.mock("@/context/settings-context", () => {
  const fmt = jest.requireActual("@/lib/format");
  const s = fmt.DEFAULT_SETTINGS;
  return {
    useSettings: () => ({
      settings: s,
      formatDate: (iso: string) => fmt.formatDate(iso, s),
      formatDateTime: (iso: string) => fmt.formatDateTime(iso, s),
    }),
  };
});


jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "pharmacy@test.com",
        full_name: "Pharmacy Manager",
        is_admin: false,
        active: true,
        email_verified: true,
        is_locked: false,
        last_login: null,
        profile: null,
        groups: [
          {
            app_name: "substance_tracker",
            permissions: ["read", "update", "archive", "record_custody"],
          },
        ],
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

const params = Object.assign(
  Promise.resolve({ id: "22222222-2222-2222-2222-222222222222" }),
  { status: "fulfilled" as const, value: { id: "22222222-2222-2222-2222-222222222222" } },
);

const fetchSubstance = api.fetchSubstance as jest.Mock;
const fetchCustodyRecords = api.fetchCustodyRecords as jest.Mock;
const fetchSubstanceLabel = api.fetchSubstanceLabel as jest.Mock;
const updateSubstance = api.updateSubstance as jest.Mock;
const archiveSubstance = api.archiveSubstance as jest.Mock;
const fetchReferenceValues = api.fetchReferenceValues as jest.Mock;
const getPartners = partners.getPartners as jest.Mock;

const substance = makeFullSubstance();

beforeEach(() => {
  jest.clearAllMocks();
  fetchSubstance.mockResolvedValue(substance);
  fetchCustodyRecords.mockResolvedValue([]);
  fetchSubstanceLabel.mockResolvedValue({
    substance_id: substance.id,
    number: substance.number,
    name: substance.name,
    barcode: substance.barcode,
    barcode_is_valid: true,
    batch_lot_number: substance.batch_lot_number,
    expiration_date: substance.expiration_date,
  });
  fetchReferenceValues.mockResolvedValue([]);
  getPartners.mockResolvedValue({ items: [], total: 0, page: 1, size: 20, pages: 1 });
  updateSubstance.mockResolvedValue({ ...substance, version: substance.version + 1 });
  archiveSubstance.mockResolvedValue({ ...substance, is_active: false, version: substance.version + 1 });
});

describe("Substance detail — editing Details/Storage", () => {
  it("dirties the page on a field change and saves only what changed", async () => {
    render(<SubstanceDetailPage params={params} />);

    const catalogInput = (await screen.findByLabelText(
      "Catalog number",
    )) as HTMLInputElement;
    expect(catalogInput).toBeDisabled();
    expect(screen.queryByRole("button", { name: /^save$/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
    expect(catalogInput).toBeEnabled();

    fireEvent.change(catalogInput, { target: { value: "CAT-123" } });
    expect(await screen.findByText(/unsaved changes/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() =>
      expect(updateSubstance).toHaveBeenCalledWith(substance.id, {
        catalog_number: "CAT-123",
        expected_version: substance.version,
      }),
    );
  });

  it("discards an edit back to the loaded value, and relocks the fields", async () => {
    render(<SubstanceDetailPage params={params} />);

    const catalogInput = (await screen.findByLabelText(
      "Catalog number",
    )) as HTMLInputElement;
    fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
    fireEvent.change(catalogInput, { target: { value: "Scratch value" } });
    await screen.findByText(/unsaved changes/i);

    fireEvent.click(screen.getByRole("button", { name: /discard/i }));

    await waitFor(() => expect(catalogInput.value).toBe(""));
    expect(screen.queryByText(/unsaved changes/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^edit$/i })).toBeInTheDocument();
    expect(catalogInput).toBeDisabled();
    expect(updateSubstance).not.toHaveBeenCalled();
  });

  it("lets the barcode be overridden, and sends it as the caller's own value", async () => {
    render(<SubstanceDetailPage params={params} />);

    const barcodeInput = (await screen.findByLabelText("Barcode")) as HTMLInputElement;
    expect(barcodeInput.value).toBe(substance.barcode);

    fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
    fireEvent.change(barcodeInput, { target: { value: "REPRINTED-0001" } });
    fireEvent.click(await screen.findByRole("button", { name: /^save$/i }));

    await waitFor(() =>
      expect(updateSubstance).toHaveBeenCalledWith(substance.id, {
        barcode: "REPRINTED-0001",
        expected_version: substance.version,
      }),
    );
  });

  it("saves the print size as a number, not the input's string value", async () => {
    render(<SubstanceDetailPage params={params} />);

    const sizeInput = (await screen.findByLabelText(
      /print size/i,
    )) as HTMLInputElement;
    expect(sizeInput.value).toBe("100");

    fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
    fireEvent.change(sizeInput, { target: { value: "50" } });
    fireEvent.click(await screen.findByRole("button", { name: /^save$/i }));

    await waitFor(() =>
      expect(updateSubstance).toHaveBeenCalledWith(substance.id, {
        barcode_print_size: 50,
        expected_version: substance.version,
      }),
    );
  });

  it("archives the substance from the detail header", async () => {
    render(<SubstanceDetailPage params={params} />);

    await screen.findByLabelText("Catalog number");
    fireEvent.click(screen.getByRole("button", { name: /^archive$/i }));

    await waitFor(() => expect(archiveSubstance).toHaveBeenCalledWith(substance.id));
  });

  it("shows the Audit Trail under Details & Storage, with no Comments tab", async () => {
    render(<SubstanceDetailPage params={params} />);

    await screen.findByLabelText("Catalog number");
    expect(screen.getByText("Audit Trail")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Comments" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Usage" }));
    expect(screen.queryByText("Audit Trail")).not.toBeInTheDocument();
  });
});
