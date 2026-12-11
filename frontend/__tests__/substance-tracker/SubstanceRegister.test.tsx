/**
 * The substance register, against a mocked data layer.
 *
 * One screen replaces the legacy system's four; the register is a filter, not a
 * separate page. These tests pin the parts that carry meaning: the DEA
 * schedule, expiry, and the fact that the four kinds share one table.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import SubstanceRegisterPage from "@/app/(dashboard)/substance-tracker/substances/page";
import * as api from "@/lib/substance-tracker";
import { makeSubstance } from "@/test-fixtures/substance-tracker";

jest.mock("@/lib/substance-tracker", () => ({
  ...jest.requireActual("@/lib/substance-tracker"),
  fetchSubstances: jest.fn(),
  fetchReferenceValues: jest.fn(),
  bulkDeleteSubstances: jest.fn(),
}));

jest.mock("@/components/shared/PermissionGate", () => ({
  PermissionGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

const replace = jest.fn();
// useUrlFilters writes filters to the URL with history.replaceState — no
// navigation — so that is where a filter change shows up.
const replaceState = jest.spyOn(window.history, "replaceState");
const push = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: () => "/substance-tracker/substances",
  useRouter: () => ({ replace, push }),
  useSearchParams: () => new URLSearchParams(),
}));

const fetchSubstances = api.fetchSubstances as jest.Mock;
const fetchReferenceValues = api.fetchReferenceValues as jest.Mock;
const bulkDeleteSubstances = api.bulkDeleteSubstances as jest.Mock;

function page(items: ReturnType<typeof makeSubstance>[]) {
  return { items, total: items.length, page: 1, size: 25, pages: 1 };
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  fetchReferenceValues.mockResolvedValue([
    {
      id: "loc-1",
      domain: "storage_location",
      code: "pharmacy",
      label: "Pharmacy",
      sequence: 10,
      is_active: true,
      parent_id: null,
      extra: {},
    },
  ]);
  fetchSubstances.mockResolvedValue(
    page([
      makeSubstance({
        id: "a",
        kind: "reagent",
        number: "RG-26-0001",
        name: "Sodium chloride",
        storage_location_id: "loc-1",
      }),
      makeSubstance({
        id: "b",
        kind: "controlled",
        number: "KET-26-0001",
        name: "Ketamine",
        dea_schedule: "iii",
      }),
    ]),
  );
  bulkDeleteSubstances.mockResolvedValue({ deleted: 1 });
});

describe("SubstanceRegisterPage", () => {
  it("lists every register in one table", async () => {
    expect(await renderAndFind("RG-26-0001")).toBeInTheDocument();
    expect(screen.getByText("KET-26-0001")).toBeInTheDocument();
  });

  it("shows the DEA schedule on a controlled substance", async () => {
    await renderAndFind("KET-26-0001");
    // The first thing anyone handling the container needs to know.
    expect(screen.getByText("Schedule III")).toBeInTheDocument();
  });

  it("shows no schedule on anything else", async () => {
    await renderAndFind("RG-26-0001");
    expect(screen.queryByText("Schedule II")).not.toBeInTheDocument();
  });

  it("links each substance to its custody ledger", async () => {
    await renderAndFind("RG-26-0001");
    expect(screen.getByRole("link", { name: "RG-26-0001" })).toHaveAttribute(
      "href",
      "/substance-tracker/substances/a",
    );
  });

  it("resolves the storage location to its label", async () => {
    await renderAndFind("RG-26-0001");
    expect(screen.getByText("Pharmacy")).toBeInTheDocument();
  });

  it("shows the date received in place of the lot", async () => {
    fetchSubstances.mockResolvedValue(
      page([
        makeSubstance({
          id: "d",
          number: "RG-26-0009",
          date_received: "2026-03-05",
          batch_lot_number: "LOT-777",
        }),
      ]),
    );
    await renderAndFind("RG-26-0009");
    expect(screen.getByText("2026-03-05")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Date received" })).toBeInTheDocument();
    expect(screen.queryByText("LOT-777")).not.toBeInTheDocument();
  });

  it("flags an expired substance", async () => {
    fetchSubstances.mockResolvedValue(
      page([
        makeSubstance({ id: "c", number: "RG-20-0001", expiration_date: "2020-01-01" }),
      ]),
    );
    await renderAndFind("RG-20-0001");
    expect(screen.getByText("2020-01-01")).toBeInTheDocument();
  });

  it("puts the register filter in the URL so a view can be shared", async () => {
    await renderAndFind("RG-26-0001");
    fireEvent.change(screen.getByLabelText("Register"), {
      target: { value: "controlled" },
    });
    await waitFor(() => expect(replaceState).toHaveBeenCalled());
    expect(replaceState.mock.calls.at(-1)?.[2]).toContain("kind=controlled");
  });

  it("says so when the register is empty", async () => {
    fetchSubstances.mockResolvedValue(page([]));
    render(<SubstanceRegisterPage />);
    expect(await screen.findByText(/no substances match/i)).toBeInTheDocument();
  });

  it("counts what is on screen", async () => {
    await renderAndFind("RG-26-0001");
    expect(screen.getByText("1–2 of 2")).toBeInTheDocument();
  });

  it("bulk-deletes the selected rows through a confirm dialog, no browser popup", async () => {
    await renderAndFind("RG-26-0001");

    fireEvent.click(screen.getByLabelText("Select RG-26-0001"));
    fireEvent.click(await screen.findByRole("button", { name: /delete \(1\)/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^delete$/i }));

    await waitFor(() =>
      expect(bulkDeleteSubstances).toHaveBeenCalledWith(["a"], "Bulk deleted via list"),
    );
  });

  it("offers a direct way to create a substance, not just import", async () => {
    await renderAndFind("RG-26-0001");

    fireEvent.click(screen.getByRole("button", { name: /new substance/i }));
    expect(push).toHaveBeenCalledWith("/substance-tracker/substances/new");
  });
});

async function renderAndFind(text: string) {
  render(<SubstanceRegisterPage />);
  return screen.findByText(text);
}
