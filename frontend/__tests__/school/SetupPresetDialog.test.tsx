/**
 * The "Fill in for me" dialog of grade levels, programmes and closures,
 * against a mocked data layer: what fits the school starts ticked, what is
 * already there can't be ticked, only the ticked keys are sent, and anything
 * the server skipped is listed with its reason.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { SetupPresetDialog } from "@/components/school/SetupPresetDialog";
import * as api from "@/lib/school";
import type { PresetCatalog, PresetItem } from "@/lib/school";

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchSetupPresets: jest.fn(),
  populateSetupPresets: jest.fn(),
  fetchAcademicYears: jest.fn(),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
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

const fetchSetupPresets = api.fetchSetupPresets as jest.Mock;
const populate = api.populateSetupPresets as jest.Mock;

function item(key: string, overrides: Partial<PresetItem> = {}): PresetItem {
  return {
    key,
    label: key,
    detail: null,
    status: "new",
    reason: null,
    note: null,
    suggested: false,
    ...overrides,
  };
}

const CATALOG: PresetCatalog = {
  detected_levels: ["primary"],
  reason: "From the school type 'Primary'.",
  academic_year: null,
  groups: [
    {
      key: "kg",
      label: "Kindergarten",
      description: "KG 1 and KG 2.",
      items: [item("KG 1", { suggested: true }), item("KG 2", { suggested: true })],
    },
    {
      key: "primary",
      label: "Primary",
      description: "Basic 1 to Basic 6.",
      items: [item("Primary 1", { status: "exists", reason: "Already in the list." })],
    },
    {
      key: "jhs",
      label: "JHS",
      description: "Basic 7 to Basic 9.",
      items: [item("JHS 1")],
    },
  ],
};

beforeEach(() => {
  jest.clearAllMocks();
  fetchSetupPresets.mockResolvedValue(CATALOG);
});

function open(onDone = jest.fn(), onClose = jest.fn()) {
  render(
    <SetupPresetDialog
      open
      onClose={onClose}
      kind="grade-levels"
      title="Fill in the grade levels"
      onDone={onDone}
    />,
  );
  return { onDone, onClose };
}

it("ticks what fits the school and sends only the ticked keys", async () => {
  populate.mockResolvedValue({ created: ["KG 1", "JHS 1"], skipped: [] });
  const { onDone, onClose } = open();

  expect(await screen.findByText("Basic 1 to Basic 6.")).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: /KG 1/ })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: /JHS 1/ })).not.toBeChecked();
  const existing = screen.getByRole("checkbox", { name: /Primary 1/ });
  expect(existing).toBeDisabled();
  expect(screen.getByText("Already added")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("checkbox", { name: /KG 2/ }));
  fireEvent.click(screen.getByRole("checkbox", { name: /JHS 1/ }));
  fireEvent.click(screen.getByRole("button", { name: "Add 2" }));

  await waitFor(() =>
    expect(populate).toHaveBeenCalledWith("grade-levels", { items: ["KG 1", "JHS 1"] }),
  );
  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect(onDone).toHaveBeenCalled();
});

it("lists what the server left out, and why", async () => {
  populate.mockResolvedValue({
    created: ["KG 1"],
    skipped: [{ label: "KG 2", reason: "Already in the list." }],
  });
  const { onClose } = open();
  fireEvent.click(await screen.findByRole("button", { name: "Add 2" }));
  expect(await screen.findByText(/These were left out/)).toBeInTheDocument();
  expect(screen.getByText("KG 2")).toBeInTheDocument();
  expect(screen.getByText("Already in the list.")).toBeInTheDocument();
  expect(onClose).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(onClose).toHaveBeenCalled();
});

it("says how to set the school type when it can't tell", async () => {
  fetchSetupPresets.mockResolvedValue({ ...CATALOG, detected_levels: [], reason: null });
  open();
  expect(await screen.findByText(/couldn't tell the school's level/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "School Profile" })).toHaveAttribute(
    "href",
    "/school/config/profile",
  );
});

it("shows a closure's dates in the company's format, not the server's wording", async () => {
  (api.fetchAcademicYears as jest.Mock).mockResolvedValue([{ id: "y1", name: "2026/27" }]);
  fetchSetupPresets.mockResolvedValue({
    ...CATALOG,
    academic_year: { id: "y1", name: "2026/27" },
    groups: [
      {
        key: "holidays",
        label: "Public holidays",
        description: "Ghana's statutory public holidays in this academic year.",
        items: [
          item("Christmas Day|2026-12-25", {
            label: "Christmas Day",
            detail: "SERVER WORDING",
            start: "2026-12-25",
            end: "2026-12-25",
            outside_terms: true,
          }),
        ],
      },
    ],
  });
  render(
    <SetupPresetDialog
      open
      onClose={jest.fn()}
      kind="closures"
      title="Fill in the closures"
      onDone={jest.fn()}
    />,
  );
  expect(await screen.findByText(/Falls outside the terms\./)).toBeInTheDocument();
  expect(screen.getByText(/2026/, { selector: "span.text-xs" })).toBeInTheDocument();
  expect(screen.queryByText("SERVER WORDING")).not.toBeInTheDocument();
});
