/**
 * Export buttons on the study and deviation records (Nii, 2026-10-16/17):
 * each shows only on the record picked as its template's Record, with the
 * template ready (uploaded, every variable matched or mapped), and for the
 * Documents right that exports it. It opens the Word and PDF downloads; the
 * Change Order's takes the Date of MSA.
 */

import { render, screen, fireEvent, waitFor } from "@/test-utils";
import {
  DeviationRecordExports,
  StudyRecordExports,
} from "@/app/(dashboard)/documents/components/RecordExports";
import * as dm from "@/lib/document-management";

const PERMS = new Set<string>();

jest.mock("@/lib/document-management", () => ({
  ...jest.requireActual("@/lib/document-management"),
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

const fetchStudyExportSummary = dm.fetchStudyExportSummary as jest.Mock;
const fetchDeviationExportSummary = dm.fetchDeviationExportSummary as jest.Mock;
const exportChangeOrder = dm.exportChangeOrder as jest.Mock;
const exportFormulationSheet = dm.exportFormulationSheet as jest.Mock;
const exportDeviationReport = dm.exportDeviationReport as jest.Mock;

/** `onRecord`: which templates were set up on this study (and are ready). */
function study(onRecord: { change_order: boolean; formulation_sheet: boolean }): dm.StudyExportSummary {
  return {
    study_id: "s1",
    study_number: "1126-0011",
    title: "28-day oral toxicity of HT-201 in rats",
    sponsor_name: "Halcyon Therapeutics Inc",
    order_number: "SO00001",
    approved_change_orders: 1,
    draft_change_orders: 1,
    test_articles: 1,
    reagents: 1,
    templates: [
      { discriminator: "change_order", label: "Change Order", uploaded: true, ready: true, on_record: onRecord.change_order },
      {
        discriminator: "formulation_sheet",
        label: "Formulation Sheet",
        uploaded: true,
        ready: true,
        on_record: onRecord.formulation_sheet,
      },
    ],
  };
}

const DEVIATION: dm.DeviationExportSummary = {
  deviation_id: "d1",
  deviation_number: "DEV-2026-0001",
  state: "completed",
  discriminator: "deviation_study_sop",
  label: "Study – SOP deviation",
  template_uploaded: true,
  template_ready: true,
  template_on_record: true,
  signatures: [],
};

beforeEach(() => {
  PERMS.clear();
  jest.clearAllMocks();
  fetchStudyExportSummary.mockResolvedValue(study({ change_order: true, formulation_sheet: true }));
  fetchDeviationExportSummary.mockResolvedValue(DEVIATION);
  for (const fn of [exportChangeOrder, exportFormulationSheet, exportDeviationReport]) {
    fn.mockResolvedValue(new Blob(["docx"]));
  }
});

describe("Study record exports", () => {
  it("gives a Manager Export CO To Word, with the Date of MSA", async () => {
    PERMS.add("export_change_order");
    render(<StudyRecordExports studyId="s1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Export CO To Word" }));
    expect(screen.queryByRole("button", { name: "Formulation Sheet" })).not.toBeInTheDocument();

    expect(screen.getByText("1126-0011 · 1 approved · 1 draft (printed too)")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Date of MSA"), { target: { value: "2025-03-01" } });
    fireEvent.click(screen.getByRole("button", { name: /Change Order \(\.docx\)/ }));
    await waitFor(() => expect(exportChangeOrder).toHaveBeenCalledWith("s1", "2025-03-01", "docx"));
    expect(dm.saveBlob).toHaveBeenCalledWith(expect.any(Blob), "1126-0011 Change Order.docx");
  });

  it("gives a Formulation Sheet Verifier the Formulation Sheet only", async () => {
    PERMS.add("export_formulation");
    render(<StudyRecordExports studyId="s1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Formulation Sheet" }));
    expect(screen.queryByRole("button", { name: "Export CO To Word" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Formulation Sheet \(\.pdf\)/ }));
    await waitFor(() => expect(exportFormulationSheet).toHaveBeenCalledWith("s1", "pdf"));
  });

  it("shows nothing on a study its template was not set up on", async () => {
    PERMS.add("export_change_order");
    PERMS.add("export_formulation");
    fetchStudyExportSummary.mockResolvedValue(study({ change_order: false, formulation_sheet: true }));
    render(<StudyRecordExports studyId="s1" />);
    expect(await screen.findByRole("button", { name: "Formulation Sheet" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Export CO To Word" })).not.toBeInTheDocument();
  });

  it("asks nothing of Documents for someone without its export rights", () => {
    PERMS.add("read");
    const { container } = render(<StudyRecordExports studyId="s1" />);
    expect(container).toBeEmptyDOMElement();
    expect(fetchStudyExportSummary).not.toHaveBeenCalled();
  });
});

describe("Deviation record exports", () => {
  it("gives Export Deviation To Word on the deviation its template was set up on", async () => {
    PERMS.add("export_deviation");
    render(<DeviationRecordExports deviationId="d1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Export Deviation To Word" }));
    expect(screen.getByText("DEV-2026-0001 · Study – SOP deviation")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Deviation report \(\.docx\)/ }));
    await waitFor(() => expect(exportDeviationReport).toHaveBeenCalledWith("d1", "docx"));
  });

  it("shows nothing for an unclassified deviation, or one the template was not set up on", async () => {
    PERMS.add("export_deviation");
    fetchDeviationExportSummary.mockResolvedValue({
      ...DEVIATION,
      discriminator: null,
      label: null,
      template_ready: false,
      template_on_record: false,
    });
    const { container, unmount } = render(<DeviationRecordExports deviationId="d1" />);
    await waitFor(() => expect(fetchDeviationExportSummary).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
    unmount();

    fetchDeviationExportSummary.mockResolvedValue({ ...DEVIATION, template_on_record: false });
    const second = render(<DeviationRecordExports deviationId="d2" />);
    await waitFor(() => expect(fetchDeviationExportSummary).toHaveBeenCalledWith("d2"));
    expect(second.container).toBeEmptyDOMElement();
  });
});
