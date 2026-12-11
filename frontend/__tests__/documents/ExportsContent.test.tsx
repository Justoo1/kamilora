/**
 * Exports: pick a study, read what the document will carry, download it;
 * a missing template or classification is said in words, not a dead button.
 */

import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { ExportsContent } from "@/app/(dashboard)/documents/components/ExportsContent";
import * as dm from "@/lib/document-management";

const PERMS = new Set<string>(["read"]);

jest.mock("@/lib/document-management", () => ({
  ...jest.requireActual("@/lib/document-management"),
  lookupStudies: jest.fn(),
  lookupDeviations: jest.fn(),
  fetchStudyExportSummary: jest.fn(),
  fetchDeviationExportSummary: jest.fn(),
  exportChangeOrder: jest.fn(),
  exportFormulationSheet: jest.fn(),
  exportDeviationReport: jest.fn(),
  saveBlob: jest.fn(),
}));
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: true,
    canCreate: false,
    canUpdate: false,
    canDelete: false,
    canSeePersonalData: false,
    has: (action: string) => PERMS.has(action),
  }),
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    decimalAccuracy: 2,
    defaultCurrency: "USD",
    formatDate: (iso: string) => iso.slice(0, 10),
    formatDateTime: (iso: string) => iso,
  }),
}));

const lookupStudies = dm.lookupStudies as jest.Mock;
const lookupDeviations = dm.lookupDeviations as jest.Mock;
const fetchStudyExportSummary = dm.fetchStudyExportSummary as jest.Mock;
const fetchDeviationExportSummary = dm.fetchDeviationExportSummary as jest.Mock;
const exportChangeOrder = dm.exportChangeOrder as jest.Mock;
const saveBlob = dm.saveBlob as jest.Mock;

const STUDY_SUMMARY: dm.StudyExportSummary = {
  study_id: "s1",
  study_number: "S00042",
  title: "Rat toxicology, 28 day",
  sponsor_name: "Deciphera Pharmaceuticals",
  order_number: "SO0007",
  approved_change_orders: 2,
  draft_change_orders: 1,
  test_articles: 2,
  reagents: 1,
  templates: [
    { discriminator: "change_order", label: "Change Order", uploaded: true, ready: true, on_record: false },
    { discriminator: "formulation_sheet", label: "Formulation Sheet", uploaded: false, ready: false, on_record: false },
  ],
};

const DEVIATION_SUMMARY: dm.DeviationExportSummary = {
  deviation_id: "d1",
  deviation_number: "DEV-2026-0007",
  state: "completed",
  discriminator: "deviation_study_sop",
  label: "Study – SOP deviation",
  template_uploaded: true,
  template_ready: true,
  template_on_record: false,
  signatures: [
    { meaning: "deviation_author_sign", label: "Author", signed: true, signed_at: "2026-10-08T10:00:00Z", signer_name: "Ivan Investigator", has_image: true },
    { meaning: "deviation_final_sign", label: "Study Director", signed: false, signed_at: null, signer_name: null, has_image: false },
    { meaning: "deviation_review", label: "Study Director acknowledgement (review)", signed: true, signed_at: "2026-10-07T10:00:00Z", signer_name: "Quinn Reviewer", has_image: false },
  ],
};


beforeEach(() => {
  PERMS.clear();
  PERMS.add("read");
  lookupStudies.mockResolvedValue([{ id: "s1", study_number: "S00042", title: "Rat toxicology, 28 day" }]);
  lookupDeviations.mockResolvedValue([
    { id: "d1", deviation_number: "DEV-2026-0007", state: "completed", classification: "study", secondary_classification: "sop", discriminator: "deviation_study_sop", label: "Study – SOP deviation" },
  ]);
  fetchStudyExportSummary.mockResolvedValue(STUDY_SUMMARY);
  fetchDeviationExportSummary.mockResolvedValue(DEVIATION_SUMMARY);
  exportChangeOrder.mockResolvedValue(new Blob(["docx"]));
});

describe("Exports", () => {
  it("shows what a study's documents will carry and downloads the Change Order with the MSA date", async () => {
    PERMS.add("export_change_order");
    render(<ExportsContent />);
    const studyInput = screen.getAllByRole("combobox")[0];
    fireEvent.focus(studyInput);
    fireEvent.change(studyInput, { target: { value: "S00" } });
    fireEvent.click(await screen.findByRole("button", { name: /S00042/ }));

    expect(await screen.findByText("Deciphera Pharmaceuticals")).toBeInTheDocument();
    expect(screen.getByText("2 approved · 1 draft (printed too)")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Date of MSA"), { target: { value: "2025-03-01" } });
    fireEvent.click(screen.getByRole("button", { name: /Change Order \(\.docx\)/ }));
    await waitFor(() => expect(exportChangeOrder).toHaveBeenCalledWith("s1", "2025-03-01", "docx"));
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(expect.any(Blob), "S00042 Change Order.docx"));

    // The same document as a PDF (SPEC q3).
    fireEvent.click(screen.getByRole("button", { name: "Change Order (.pdf)" }));
    await waitFor(() => expect(exportChangeOrder).toHaveBeenLastCalledWith("s1", "2025-03-01", "pdf"));
    await waitFor(() => expect(saveBlob).toHaveBeenLastCalledWith(expect.any(Blob), "S00042 Change Order.pdf"));
  });

  it("explains a missing template instead of offering a button that cannot work", async () => {
    PERMS.add("export_formulation");
    render(<ExportsContent />);
    const studyInput = screen.getAllByRole("combobox")[0];
    fireEvent.focus(studyInput);
    fireEvent.change(studyInput, { target: { value: "S00" } });
    fireEvent.click(await screen.findByRole("button", { name: /S00042/ }));

    expect(await screen.findByText("2 test articles · 1 reagent")).toBeInTheDocument();
    expect(screen.getByText(/No Formulation Sheet template uploaded yet/)).toBeInTheDocument();
    expect(screen.getByText(/Ask a Document Management Manager/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Formulation Sheet \(\.docx\)/ })).not.toBeInTheDocument();
    // No Change Order right: no money on screen for this role.
    expect(screen.queryByLabelText("Date of MSA")).not.toBeInTheDocument();
  });

  it("shows a User the deviation reports only", async () => {
    // Odoo drew the User neither study button; deviation reports had no group.
    PERMS.add("export_deviation");
    render(<ExportsContent />);
    expect(screen.getByText("Deviation reports")).toBeInTheDocument();
    expect(screen.queryByText("Study documents")).not.toBeInTheDocument();
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
  });

  it("shows a Formulation Sheet Verifier the study documents", async () => {
    PERMS.add("export_deviation");
    PERMS.add("export_formulation");
    render(<ExportsContent />);
    expect(screen.getByText("Study documents")).toBeInTheDocument();
    expect(screen.getAllByRole("combobox")).toHaveLength(2);
  });

  it("lists a deviation's signatures and the report it would produce", async () => {
    PERMS.add("export_deviation");
    render(<ExportsContent />);
    const deviationInput = screen.getByRole("combobox");
    fireEvent.focus(deviationInput);
    fireEvent.change(deviationInput, { target: { value: "DEV" } });
    fireEvent.click(await screen.findByRole("button", { name: /DEV-2026-0007/ }));

    expect(await screen.findByText("Study – SOP deviation")).toBeInTheDocument();
    // The Deviation Tracker's name for the state, not the stored "completed".
    expect(await screen.findByText("Completed")).toBeInTheDocument();
    const signatures = await screen.findByRole("list", { name: "Signatures" });
    expect(signatures).toHaveTextContent("Author Ivan Investigator · 2026-10-08");
    expect(signatures).toHaveTextContent("Quinn Reviewer · 2026-10-07 · no drawn signature");
    // The icon mock keeps the icon name, not its aria-label.
    expect(signatures.querySelectorAll('[data-icon="Check"]')).toHaveLength(2);
    expect(signatures.querySelectorAll('[data-icon="Minus"]')).toHaveLength(1);
    expect(screen.getByRole("button", { name: /Deviation report \(\.docx\)/ })).toBeInTheDocument();
  });

  it("says an unclassified deviation cannot be exported yet", async () => {
    PERMS.add("export_deviation");
    fetchDeviationExportSummary.mockResolvedValue({
      ...DEVIATION_SUMMARY,
      discriminator: null,
      label: null,
      template_uploaded: false,
      template_ready: false,
    });
    render(<ExportsContent />);
    const deviationInput = screen.getByRole("combobox");
    fireEvent.focus(deviationInput);
    fireEvent.change(deviationInput, { target: { value: "DEV" } });
    fireEvent.click(await screen.findByRole("button", { name: /DEV-2026-0007/ }));

    expect(await screen.findByText(/needs a classification and a secondary classification/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Deviation report \(\.docx\)/ })).not.toBeInTheDocument();
  });
});
