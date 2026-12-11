/**
 * Templates list: Odoo's columns (Name, Document, Model, Change Order
 * Template) plus Record (a study's own template, or the default), a Create
 * button and selection for a Document Management Manager only, rows that open the record.
 */

import { render, screen, within, fireEvent, waitFor } from "@/test-utils";
import { TemplatesContent } from "@/app/(dashboard)/documents/components/TemplatesContent";
import * as dm from "@/lib/document-management";

const PERMS = new Set<string>(["read"]);
const push = jest.fn();

jest.mock("@/lib/document-management", () => ({
  ...jest.requireActual("@/lib/document-management"),
  fetchTemplates: jest.fn(),
  bulkDeleteTemplates: jest.fn(),
  fetchTemplateFile: jest.fn(),
  saveBlob: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/documents/templates",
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

const fetchTemplates = dm.fetchTemplates as jest.Mock;
const bulkDeleteTemplates = dm.bulkDeleteTemplates as jest.Mock;

function template(overrides: Partial<dm.DocumentTemplate>): dm.DocumentTemplate {
  return {
    id: "t1",
    entity: "study",
    discriminator: "change_order",
    discriminator_label: "Change Order",
    name: "Change Order Template",
    file_name: "Change Order Template.docx",
    size_bytes: 41_979,
    sha256: "abc",
    tags: ["study_number", "study_title"],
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
    ...overrides,
  };
}

const TEMPLATES = [
  template({}),
  template({
    id: "t2",
    discriminator: "formulation_sheet",
    discriminator_label: "Formulation Sheet",
    name: "Pharmacy Template",
    file_name: "Pharmacy Template.docx",
    size_bytes: 29_201,
    sample_record_id: "s1",
    sample_record: { id: "s1", label: "1126-0011", detail: "Rat study" },
  }),
  template({
    id: "t3",
    entity: "deviation",
    discriminator: "deviation_study_sop",
    discriminator_label: "Study – SOP deviation",
    name: "Study-SOP Deviation template",
    file_name: "study-sop.docx",
    size_bytes: 2_097_152,
    tags: ["deviation_number", "Study_Day(s)", "mystery"],
    unknown_tags: ["mystery"],
    invalid_tags: ["Study_Day(s)"],
  }),
];

function page(items: dm.DocumentTemplate[]) {
  return { items, total: items.length, page: 1, size: 25, pages: 1 };
}

beforeEach(() => {
  PERMS.clear();
  PERMS.add("read");
  push.mockReset();
  fetchTemplates.mockResolvedValue(page(TEMPLATES));
  bulkDeleteTemplates.mockResolvedValue({ done: 1, skipped: [] });
});

describe("Templates", () => {
  it("shows Odoo's columns for each template", async () => {
    render(<TemplatesContent />);
    // Wait for a row: the column headers carry the same words and render first.
    const co = (await screen.findByText("Change Order Template.docx")).closest("tr")!;
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Name",
      "Document",
      "Model",
      "Record",
      "Change Order Template",
    ]);
    expect(within(co).getByText("Change Order Template")).toBeInTheDocument();
    expect(within(co).getByText("Change Order Template.docx")).toBeInTheDocument();
    expect(within(co).getByText("41 KB")).toBeInTheDocument();
    expect(within(co).getByText("Study")).toBeInTheDocument();
    expect(within(co).getByRole("checkbox", { name: "Change Order Template: Change Order Template" })).toBeChecked();

    // The default says so; a study's own template names the study.
    expect(within(co).getByText("Default")).toBeInTheDocument();
    const pharmacy = screen.getByText("Pharmacy Template.docx").closest("tr")!;
    expect(within(pharmacy).getByText("1126-0011")).toBeInTheDocument();
    expect(within(pharmacy).getByRole("checkbox", { name: "Pharmacy Template: Change Order Template" })).not.toBeChecked();

    const sop = screen.getByText("study-sop.docx").closest("tr")!;
    expect(within(sop).getByText("Deviation Tracker")).toBeInTheDocument();
    expect(within(sop).getByText("2.0 MB")).toBeInTheDocument();
  });

  it("opens the record when a row is clicked", async () => {
    render(<TemplatesContent />);
    const row = (await screen.findByText("Pharmacy Template.docx")).closest("tr")!;
    fireEvent.click(within(row).getByText("Pharmacy Template"));
    expect(push).toHaveBeenCalledWith("/documents/templates/t2");
  });

  it("hides Create, Delete and selection from a User or a Formulation Sheet Verifier", async () => {
    render(<TemplatesContent />);
    await screen.findByText("Change Order Template.docx");
    expect(screen.queryByRole("link", { name: /Create/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "Select all" })).not.toBeInTheDocument();
  });

  it("gives a Manager Create and a confirmed bulk delete", async () => {
    PERMS.add("configure");
    PERMS.add("delete");
    render(<TemplatesContent />);
    await screen.findByText("Change Order Template.docx");
    expect(screen.getByRole("link", { name: /Create/ })).toHaveAttribute("href", "/documents/templates/new");

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Change Order Template" }));
    expect(push).not.toHaveBeenCalled(); // ticking a row does not open it
    fireEvent.click(screen.getByRole("button", { name: /Delete \(1\)/ }));
    expect(screen.getByText("Delete this template?")).toBeVisible();
    expect(screen.getByText("The document that uses it cannot be exported until a new one is created.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(bulkDeleteTemplates).toHaveBeenCalled());
    expect(bulkDeleteTemplates.mock.calls[0][0]).toEqual(["t1"]);
    expect(await screen.findByRole("status")).toHaveTextContent("Deleted 1.");
  });

  it("words the bulk delete for several templates", async () => {
    PERMS.add("configure");
    PERMS.add("delete");
    render(<TemplatesContent />);
    await screen.findByText("Change Order Template.docx");
    fireEvent.click(screen.getByRole("checkbox", { name: "Select all" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete (3)" }));
    expect(screen.getByText("Delete 3 templates?")).toBeVisible();
    expect(screen.getByText("The documents that use them cannot be exported until new ones are created.")).toBeVisible();
  });

  it("says plainly when nothing is uploaded", async () => {
    fetchTemplates.mockResolvedValue(page([]));
    render(<TemplatesContent />);
    expect(await screen.findByText("No templates yet")).toBeInTheDocument();
    expect(screen.getByText(/A Document Management Manager uploads/)).toBeInTheDocument();
  });
});
