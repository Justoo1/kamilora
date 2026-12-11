/**
 * The "Upload Word Template" form: Odoo's fields and their behaviour, the
 * ticks turned into one document kind, edits that send only the form, and
 * the Record field and Variables panel (Nii, 2026-10-16).
 */

import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import { TemplateFormContent } from "@/app/(dashboard)/documents/components/TemplateFormContent";
import * as dm from "@/lib/document-management";
import { ApiError } from "@/lib/api-client";

const PERMS = new Set<string>(["read", "configure"]);
const push = jest.fn();

jest.mock("@/lib/document-management", () => ({
  ...jest.requireActual("@/lib/document-management"),
  fetchTemplate: jest.fn(),
  fetchContract: jest.fn(),
  checkTemplate: jest.fn(),
  createTemplate: jest.fn(),
  updateTemplate: jest.fn(),
  deleteTemplate: jest.fn(),
  fetchTemplateFile: jest.fn(),
  fetchSampleValues: jest.fn(),
  lookupStudies: jest.fn(),
  lookupDeviations: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/documents/templates/new",
  useSearchParams: () => new URLSearchParams(),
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
    formatDateTime: (iso: string) => iso.slice(0, 10),
  }),
}));

const fetchTemplate = dm.fetchTemplate as jest.Mock;
const fetchContract = dm.fetchContract as jest.Mock;
const checkTemplate = dm.checkTemplate as jest.Mock;
const createTemplate = dm.createTemplate as jest.Mock;
const updateTemplate = dm.updateTemplate as jest.Mock;
const fetchTemplateFile = dm.fetchTemplateFile as jest.Mock;
const fetchSampleValues = dm.fetchSampleValues as jest.Mock;
const lookupStudies = dm.lookupStudies as jest.Mock;
const lookupDeviations = dm.lookupDeviations as jest.Mock;

const SAVED: dm.DocumentTemplate = {
  id: "t9",
  entity: "study",
  discriminator: "change_order",
  discriminator_label: "Change Order",
  name: "Change Order Template",
  file_name: "co.docx",
  size_bytes: 41_979,
  sha256: "abc",
  tags: ["study_number"],
  unknown_tags: [],
  invalid_tags: [],
  tag_map: {},
  unresolved_tags: [],
  sample_record_id: null,
  sample_record: null,
  uploaded_by_name: "Ada Admin",
  uploaded_at: "2023-07-18T18:50:06Z",
  created_at: null,
  updated_at: null,
};

const CHANGE_ORDER: dm.DiscriminatorInfo = {
  entity: "study",
  code: "change_order",
  label: "Change Order",
  keys: ["partner_id_name", "study_number", "date_of_msa"],
  patterns: [],
  html_keys: [],
  image_keys: [],
  list_keys: ["change_orders"],
  note: "",
  fields: [
    { key: "change_orders", label: "Change orders (list)", kind: "list" },
    { key: "date_of_msa", label: "MSA date", kind: "text" },
    { key: "partner_id_name", label: "Sponsor name", kind: "text" },
    { key: "study_number", label: "Study number", kind: "text" },
  ],
};

function tagCheck(overrides: Partial<dm.TagCheck> = {}): dm.TagCheck {
  return {
    entity: "study",
    discriminator: "change_order",
    discriminator_label: "Change Order",
    file_name: "co.docx",
    size_bytes: 2,
    tags: ["study_number"],
    known: ["study_number"],
    unknown: [],
    invalid: [],
    loop_sources: [],
    suggestions: {},
    snippets: {},
    known_fields: { study_number: { key: "study_number", label: "Study number" } },
    ok: true,
    ...overrides,
  };
}

/** A file whose variables are named its own way. */
const FOREIGN = tagCheck({
  // co.name is a word a list fills for each item: nothing to decide, not shown.
  tags: ["study_number", "Client_Name", "Study_no", "MSA Date", "co.name"],
  known: ["study_number", "co.name"],
  unknown: ["Client_Name", "Study_no"],
  invalid: ["MSA Date"],
  suggestions: { "MSA Date": "date_of_msa" },
  snippets: { Client_Name: "…is between {{Client_Name}} (“Sponsor”) and Brightway Science…" },
  ok: false,
});

function docx(name = "co.docx") {
  return new File(["PK"], name, {
    type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  });
}

function newChangeOrder() {
  render(<TemplateFormContent />);
  fireEvent.change(screen.getByLabelText(/Select a Model/), { target: { value: "study" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "Change Order Template" }));
}

function upload(file = docx()) {
  fireEvent.change(screen.getByLabelText(/^Document/), { target: { files: [file] } });
  return file;
}

/** Choose `label` in the panel's picker for `tag`. */
function mapTo(tag: string, label: string) {
  fireEvent.click(screen.getByRole("button", { name: new RegExp(tag.replace(/[()]/g, "\\$&")) }));
  fireEvent.mouseDown(screen.getByText(label, { selector: "li span" }));
}

beforeEach(() => {
  PERMS.clear();
  PERMS.add("read");
  PERMS.add("configure");
  push.mockReset();
  jest.clearAllMocks();
  fetchContract.mockResolvedValue({ discriminators: [CHANGE_ORDER] });
  checkTemplate.mockResolvedValue(tagCheck());
  createTemplate.mockResolvedValue(SAVED);
  updateTemplate.mockResolvedValue({ ...SAVED, name: "Renamed" });
  fetchTemplate.mockResolvedValue(SAVED);
  fetchTemplateFile.mockResolvedValue(new Blob(["PK"]));
  fetchSampleValues.mockResolvedValue({ record: null, values: {} });
  lookupStudies.mockResolvedValue([]);
  lookupDeviations.mockResolvedValue([]);
});

describe("Upload Word Template form", () => {
  it("has Odoo's fields, and Change Order and Pharmacy grey each other out", () => {
    render(<TemplateFormContent />);
    expect(screen.getByText("Upload Word Template")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toBeInTheDocument();
    expect(screen.getByLabelText(/Select a Model/)).toBeInTheDocument();
    expect(screen.getByText("Upload your file")).toBeInTheDocument();
    const co = screen.getByRole("checkbox", { name: "Change Order Template" });
    const pharmacy = screen.getByRole("checkbox", { name: "Pharmacy Template" });
    expect(screen.getByRole("checkbox", { name: "Is Deviation Report" })).toBeInTheDocument();
    // Deviation Report Type only once Is Deviation Report is ticked.
    expect(screen.queryByLabelText(/Deviation Report Type/)).not.toBeInTheDocument();

    fireEvent.click(co);
    expect(pharmacy).toBeDisabled();
    fireEvent.click(co);
    fireEvent.click(pharmacy);
    expect(co).toBeDisabled();

    fireEvent.click(screen.getByRole("checkbox", { name: "Is Deviation Report" }));
    expect(screen.getByLabelText(/Deviation Report Type/)).toBeInTheDocument();
  });

  it("offers Study and Deviation Tracker as the models, and a Record once one is chosen", () => {
    render(<TemplateFormContent />);
    const models = within(screen.getByLabelText(/Select a Model/)).getAllByRole("option");
    expect(models.map((o) => o.textContent)).toEqual(["", "Study", "Deviation Tracker"]);
    expect(screen.getByLabelText("Record")).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Select a Model/), { target: { value: "study" } });
    expect(screen.getByLabelText("Record")).toBeEnabled();
  });

  it("creates a Change Order template from Study + Change Order Template, checking the tags first", async () => {
    newChangeOrder();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Change Order Template" } });
    const file = upload();

    expect(await screen.findByText("1 variable, all matched.")).toBeInTheDocument();
    // React Query passes the mutation a second, internal argument; the first
    // is what the form sent.
    expect(checkTemplate.mock.calls[0][0]).toEqual({ entity: "study", discriminator: "change_order", file });
    // Everything matches: no split.
    expect(screen.queryByRole("complementary", { name: "Variables" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(createTemplate).toHaveBeenCalledWith({
        entity: "study",
        discriminator: "change_order",
        name: "Change Order Template",
        file,
        tagMap: {},
        sampleRecordId: null,
      }),
    );
    // Save and close: back to the list.
    expect(push).toHaveBeenCalledWith("/documents/templates");
  });

  it("splits the page when variables do not match, and saves once each is mapped", async () => {
    checkTemplate.mockResolvedValue(FOREIGN);
    newChangeOrder();
    const file = upload();

    const panel = await screen.findByRole("complementary", { name: "Variables" });
    expect(within(panel).getByRole("status")).toHaveTextContent("2 to resolve");
    // The ones to map come first, then the ones that match.
    const codes = () => within(panel).getAllByText(/^{{/, { selector: "code" }).map((c) => c.textContent);
    expect(codes()).toEqual(["{{Client_Name}}", "{{Study_no}}", "{{MSA Date}}"]);
    // The one that already matches is folded away until asked for.
    fireEvent.click(within(panel).getByRole("button", { name: "Show 1 that matches" }));
    expect(codes()).toEqual(["{{Client_Name}}", "{{Study_no}}", "{{MSA Date}}", "{{study_number}}"]);
    // The sentence the variable sits in, the variable in bold.
    const snippet = within(panel).getByTestId("snippet");
    expect(snippet.textContent).toBe("“…is between {{Client_Name}} (“Sponsor”) and Brightway Science…”");
    expect(within(snippet).getByText("{{Client_Name}}").tagName).toBe("STRONG");
    // The variable as the file has it and the field it prints. No study is
    // picked, so there is no Value column, rather than a dash on every row.
    expect(within(panel).getByText("Variable")).toBeInTheDocument();
    expect(within(panel).getByText("Field")).toBeInTheDocument();
    expect(within(panel).queryByText("Value")).not.toBeInTheDocument();
    expect(within(panel).queryByText("—")).not.toBeInTheDocument();
    // The close name is preselected and marked; the rest wait.
    expect(within(panel).getByText(/Suggested/)).toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: /MSA Date/ })).toHaveTextContent("MSA date");
    expect(screen.getByText("4 variables, 2 to resolve.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Resolve every variable before saving.")).toBeInTheDocument();
    expect(createTemplate).not.toHaveBeenCalled();

    mapTo("Client_Name", "Sponsor name");
    mapTo("Study_no", "Leave empty");
    expect(within(panel).getByRole("status")).toHaveTextContent("All resolved");

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(createTemplate).toHaveBeenCalledWith(
        expect.objectContaining({
          file,
          tagMap: { Client_Name: "partner_id_name", Study_no: "", "MSA Date": "date_of_msa" },
        }),
      ),
    );
  });

  it("picks a study as the record and shows what each variable prints", async () => {
    checkTemplate.mockResolvedValue(FOREIGN);
    lookupStudies.mockResolvedValue([{ id: "s1", study_number: "S00042", title: "Rat toxicology" }]);
    fetchSampleValues.mockResolvedValue({
      record: { id: "s1", label: "S00042", detail: "Rat toxicology" },
      values: { study_number: "S00042", partner_id_name: "Deciphera Pharmaceuticals", date_of_msa: "____" },
    });
    newChangeOrder();
    upload();
    const panel = await screen.findByRole("complementary", { name: "Variables" });
    expect(within(panel).queryByText("Value")).not.toBeInTheDocument();

    fireEvent.focus(screen.getByLabelText("Record"));
    fireEvent.click(await screen.findByRole("button", { name: /S00042/ }));
    await waitFor(() => expect(fetchSampleValues).toHaveBeenCalledWith("change_order", "s1"));
    mapTo("Client_Name", "Sponsor name");
    expect(await within(panel).findByText("Deciphera Pharmaceuticals")).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: "Show 1 that matches" }));
    expect(within(panel).getByText("S00042")).toBeInTheDocument();

    mapTo("Study_no", "Study number");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(createTemplate).toHaveBeenCalledWith(expect.objectContaining({ sampleRecordId: "s1" })),
    );
  });

  it("previews a default template with a study, and saves it with no Record", async () => {
    checkTemplate.mockResolvedValue(FOREIGN);
    lookupStudies.mockResolvedValue([{ id: "s1", study_number: "S00042", title: "Rat toxicology" }]);
    fetchSampleValues.mockResolvedValue({
      record: { id: "s1", label: "S00042", detail: "Rat toxicology" },
      values: { study_number: "S00042", partner_id_name: "Deciphera Pharmaceuticals", date_of_msa: "____" },
    });
    newChangeOrder();
    upload();
    const panel = await screen.findByRole("complementary", { name: "Variables" });
    expect(within(panel).queryByText("Value")).not.toBeInTheDocument();

    fireEvent.focus(within(panel).getByLabelText("Preview with"));
    fireEvent.click(await within(panel).findByRole("button", { name: /S00042/ }));
    await waitFor(() => expect(fetchSampleValues).toHaveBeenCalledWith("change_order", "s1"));
    // With a study to read, the Value column shows.
    expect(within(panel).getByText("Value")).toBeInTheDocument();
    mapTo("Client_Name", "Sponsor name");
    expect(await within(panel).findByText("Deciphera Pharmaceuticals")).toBeInTheDocument();
    // The template's own Record is still empty.
    expect(screen.getByLabelText("Record")).toHaveValue("");

    mapTo("Study_no", "Leave empty");
    expect(within(panel).getByText("Empty")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(createTemplate).toHaveBeenCalledWith(expect.objectContaining({ sampleRecordId: null })),
    );
  });

  it("reads the values from the template's own Record, with no preview picker", async () => {
    checkTemplate.mockResolvedValue(FOREIGN);
    lookupStudies.mockResolvedValue([{ id: "s1", study_number: "S00042", title: "Rat toxicology" }]);
    newChangeOrder();
    fireEvent.focus(screen.getByLabelText("Record"));
    fireEvent.click(await screen.findByRole("button", { name: /S00042/ }));
    upload();
    const panel = await screen.findByRole("complementary", { name: "Variables" });
    // The template has its Record: nothing to preview with.
    expect(within(panel).queryByLabelText("Preview with")).not.toBeInTheDocument();
    expect(within(panel).queryByLabelText("Preview with")).not.toBeInTheDocument();
    await waitFor(() => expect(fetchSampleValues).toHaveBeenCalledWith("change_order", "s1"));
  });

  it("fills the report type from a picked deviation, and drops the record for another type", async () => {
    lookupDeviations.mockResolvedValue([
      {
        id: "d1",
        deviation_number: "DEV-2026-0001",
        state: "draft",
        classification: "study",
        secondary_classification: "sop",
        discriminator: "deviation_study_sop",
        label: "Study – SOP deviation",
      },
    ]);
    render(<TemplateFormContent />);
    fireEvent.change(screen.getByLabelText(/Select a Model/), { target: { value: "deviation" } });
    fireEvent.focus(screen.getByLabelText("Record"));
    fireEvent.click(await screen.findByRole("button", { name: /DEV-2026-0001/ }));

    expect(screen.getByRole("checkbox", { name: "Is Deviation Report" })).toBeChecked();
    expect(screen.getByLabelText(/Deviation Report Type/)).toHaveValue("study_sop");
    expect(screen.getByText("DEV-2026-0001")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Deviation Report Type/), { target: { value: "facility_glp" } });
    expect(screen.queryByText("DEV-2026-0001")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Record")).toHaveValue("");
  });

  it("maps Deviation Tracker + Is Deviation Report + a report type to that deviation form", async () => {
    render(<TemplateFormContent />);
    fireEvent.change(screen.getByLabelText(/Select a Model/), { target: { value: "deviation" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Is Deviation Report" }));
    fireEvent.change(screen.getByLabelText(/Deviation Report Type/), { target: { value: "facility_glp" } });
    upload(docx("glp.docx"));
    await waitFor(() => expect(checkTemplate).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(createTemplate).toHaveBeenCalledWith(
        expect.objectContaining({ entity: "deviation", discriminator: "deviation_facility_glp" }),
      ),
    );
  });

  it("hides Delete without the delete right", async () => {
    render(<TemplateFormContent templateId="t9" />);
    await screen.findByDisplayValue("Change Order Template");
    expect(screen.queryByRole("button", { name: /Delete/ })).not.toBeInTheDocument();
  });

  it("says what is missing instead of saving ticks that describe no document", async () => {
    render(<TemplateFormContent />);
    fireEvent.change(screen.getByLabelText(/Select a Model/), { target: { value: "study" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Tick Change Order Template or Pharmacy Template.")).toBeInTheDocument();
    expect(screen.getByText("Upload the Word file.")).toBeInTheDocument();
    expect(createTemplate).not.toHaveBeenCalled();
  });

  it("shows the server's refusal when the document already has a template", async () => {
    createTemplate.mockRejectedValue(
      new ApiError("There is already a Change Order template, “Old CO”. Open it to replace its file.", 409, "template.kind_taken"),
    );
    newChangeOrder();
    upload();
    await waitFor(() => expect(checkTemplate).toHaveBeenCalled());
    await screen.findByText("1 variable, all matched.");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("“Old CO”");
  });

  it("opens an existing template with its ticks set and saves an edit without a new file, then closes", async () => {
    render(<TemplateFormContent templateId="t9" />);
    expect(await screen.findByDisplayValue("Change Order Template")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Change Order Template" })).toBeChecked();
    expect(screen.getByTestId("document-name")).toHaveTextContent("co.docx");
    expect(screen.getByRole("button", { name: /Download/ })).toHaveAttribute("title", "Download co.docx");
    expect(screen.getByText("1 variable, all matched.")).toBeInTheDocument();
    // A file that matches is not read again.
    expect(fetchTemplateFile).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Renamed" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(updateTemplate).toHaveBeenCalledWith("t9", {
        name: "Renamed",
        entity: "study",
        discriminator: "change_order",
        file: null,
        tagMap: {},
        sampleRecordId: null,
      }),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/documents/templates"));
  });

  it("reopens a matching default with every variable counted, numbered ones included", async () => {
    fetchTemplate.mockResolvedValue({
      ...SAVED,
      tags: ["study_number", "change_order_line_text45", "change_orders", "co.name"],
      known_fields: {
        study_number: { key: "study_number", label: "Study number" },
        change_order_line_text45: { key: "change_order_line_text45", label: "Change order 4, line 5 – description" },
        change_orders: { key: "change_orders", label: "Change orders (list)" },
      },
    });
    render(<TemplateFormContent templateId="t9" />);

    // Counted from the template's own fields, not the first few of each
    // numbered family the document lists (it said 30 of 54).
    expect(await screen.findByText("3 variables, all matched.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show variables" }));
    const panel = screen.getByRole("complementary", { name: "Variables" });
    expect(within(panel).getByRole("status")).toHaveTextContent("All 3 match");
    expect(within(panel).getByText("Change order 4, line 5 – description")).toBeInTheDocument();
    expect(within(panel).getByText("List: change_orders")).toBeInTheDocument();
    expect(within(panel).queryByText(/co.name/)).not.toBeInTheDocument();
    // Every variable matches, so the file is not read again.
    expect(checkTemplate).not.toHaveBeenCalled();
    // No study under Preview with: Variable and Field only, no dashes.
    expect(within(panel).queryByText("Value")).not.toBeInTheDocument();
    expect(within(panel).queryByText("—")).not.toBeInTheDocument();
  });

  it("reopens a mapped template with its record, its answers and the page split", async () => {
    fetchTemplate.mockResolvedValue({
      ...SAVED,
      tags: FOREIGN.tags,
      unknown_tags: FOREIGN.unknown,
      invalid_tags: FOREIGN.invalid,
      tag_map: { Client_Name: "partner_id_name", Study_no: "", "MSA Date": "date_of_msa" },
      sample_record_id: "s1",
      sample_record: { id: "s1", label: "S00042", detail: "Rat toxicology" },
    });
    checkTemplate.mockResolvedValue(FOREIGN);
    render(<TemplateFormContent templateId="t9" />);

    const panel = await screen.findByRole("complementary", { name: "Variables" });
    expect(screen.getByText("S00042")).toBeInTheDocument();
    // The stored file is read again so the panel knows its loops and names.
    await waitFor(() => expect(fetchTemplateFile).toHaveBeenCalledWith("t9"));
    await waitFor(() => expect(checkTemplate).toHaveBeenCalled());
    expect(within(panel).getByRole("status")).toHaveTextContent("All resolved");
    expect(within(panel).getByRole("button", { name: /Client_Name/ })).toHaveTextContent("Sponsor name");
    // Kept answers are not marked as suggestions.
    expect(within(panel).queryByText(/Suggested/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(updateTemplate).toHaveBeenCalledWith(
        "t9",
        expect.objectContaining({
          tagMap: { Client_Name: "partner_id_name", Study_no: "", "MSA Date": "date_of_msa" },
          sampleRecordId: "s1",
        }),
      ),
    );
  });

  it("is read-only without the configure right, the panel included", async () => {
    PERMS.delete("configure");
    fetchTemplate.mockResolvedValue({
      ...SAVED,
      tags: ["study_number", "Client_Name"],
      unknown_tags: ["Client_Name"],
      tag_map: { Client_Name: "partner_id_name" },
      sample_record: { id: "s1", label: "S00042", detail: "Rat toxicology" },
    });
    render(<TemplateFormContent templateId="t9" />);
    expect(await screen.findByDisplayValue("Change Order Template")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Delete/ })).not.toBeInTheDocument();
    expect(screen.queryByText("Upload your file")).not.toBeInTheDocument();
    expect(screen.getByTestId("record-name")).toHaveTextContent("S00042 · Rat toxicology");

    const panel = await screen.findByRole("complementary", { name: "Variables" });
    expect(within(panel).getByRole("button", { name: /Client_Name/ })).toBeDisabled();
    // Neither the file nor the record values are fetched for a reader.
    expect(fetchTemplateFile).not.toHaveBeenCalled();
    expect(fetchSampleValues).not.toHaveBeenCalled();
  });
});
