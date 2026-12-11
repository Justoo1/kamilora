/**
 * Importing a score sheet from Excel: Check shows what would change and
 * saves nothing; Import is only possible once the file has been checked and
 * has no file-level problems; rows with errors are listed with the reason.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { ScoreImportDialog } from "@/components/exams/ScoreImportDialog";
import type { ImportOutcome } from "@/lib/exams";

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), post: jest.fn(), postForm: jest.fn() },
}));

import { apiClient } from "@/lib/api-client";

const postForm = apiClient.postForm as jest.Mock;
const key = { class_subject_id: "cs-1", term_id: "term-1" };

const outcome = (overrides: Partial<ImportOutcome> = {}): ImportOutcome => ({
  total_rows: 3,
  updated: 1,
  unchanged: 1,
  error_count: 1,
  file_errors: [],
  rows: [
    { row_number: 5, student_number: "S-ama", label: "Ama Owusu", action: "update", changes: ["Class test 1: 12 → 15"], errors: [] },
    { row_number: 6, student_number: "S-kofi", label: "Kofi Mensah", action: "unchanged", changes: [], errors: [] },
    { row_number: 7, student_number: "S-x", label: "", action: "error", changes: [], errors: ["No student numbered S-x."] },
  ],
  ...overrides,
});

function chooseFile() {
  const file = new File(["x"], "scores.xlsx", {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
  fireEvent.change(screen.getByLabelText("Score file"), { target: { files: [file] } });
}

beforeEach(() => jest.clearAllMocks());

it("checks the file, shows the preview, then imports", async () => {
  const onImported = jest.fn();
  postForm.mockResolvedValueOnce(outcome()).mockResolvedValueOnce(outcome());
  render(<ScoreImportDialog sheetKey={key} title="Primary 3A · Mathematics · Term 1" onClose={jest.fn()} onImported={onImported} />);

  const importButton = screen.getByRole("button", { name: "Import" });
  expect(importButton).toBeDisabled();
  expect(importButton).toHaveAttribute("title", "Check the file first");

  chooseFile();
  fireEvent.click(screen.getByRole("button", { name: "Check file" }));
  expect(await screen.findByTestId("import-summary")).toHaveTextContent(
    "3 rows: 1 with changes, 1 unchanged, 1 with errors (left out).",
  );
  expect(postForm.mock.calls[0][0]).toBe("/exams/sheet/import/check?class_subject_id=cs-1&term_id=term-1");
  expect(screen.getByText("Class test 1: 12 → 15")).toBeInTheDocument();
  expect(screen.getByText("No student numbered S-x.")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Import" }));
  await waitFor(() => expect(onImported).toHaveBeenCalled());
  expect(postForm.mock.calls[1][0]).toBe("/exams/sheet/import?class_subject_id=cs-1&term_id=term-1");
});

it("won't import a file with file-level problems", async () => {
  postForm.mockResolvedValueOnce(
    outcome({ file_errors: ["This file is for Science, not Mathematics."], rows: [], total_rows: 0, updated: 0, unchanged: 0, error_count: 0 }),
  );
  render(<ScoreImportDialog sheetKey={key} title="t" onClose={jest.fn()} onImported={jest.fn()} />);
  chooseFile();
  fireEvent.click(screen.getByRole("button", { name: "Check file" }));
  expect(await screen.findByText("This file is for Science, not Mathematics.")).toBeInTheDocument();
  const importButton = screen.getByRole("button", { name: "Import" });
  expect(importButton).toBeDisabled();
  expect(importButton).toHaveAttribute("title", "Fix the problems with the file first");
});
