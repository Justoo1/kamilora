import { fireEvent, render, screen, within } from "@/test-utils";
import { RecordsTab } from "@/app/(dashboard)/tests/components/RecordsTab";
import { BCS_SCORES, formatWeight, signed } from "@/lib/test-management";

/**
 * The Weight tab: in grams, with the change against the previous weighing in
 * grams and as a percentage, both centred and coloured, and Performed By at
 * the far right, and a BCS Score under the date (the users' update list, 2026-09-14).
 * The popup asks In grams, Weight, Date, BCS Score, Performed By, Scale(s)
 * Asset Number Used and Comment.
 */

const list = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  weights: { list: () => list(), create: jest.fn(), update: jest.fn(), remove: jest.fn() },
  getLocations: async () => [],
  getSpeciesPolicies: async () => [],
}));
jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: async () => [
    { id: "u1", email: "me@lab.test", full_name: "Me", active: true },
    { id: "u2", email: "tabitha@lab.test", full_name: "Tabitha Frye", active: true },
  ],
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: false, groups: [{ app_name: "test_management", permissions: ["read", "create", "update"] }] },
      accessToken: "t",
    },
  }),
}));

const row = (over: Record<string, unknown>) => ({
  id: "w",
  test_system_id: "a1",
  grams: "469.3",
  value_entered: "469.3",
  unit_entered: "grams",
  weighed_on: "2026-08-20",
  recorded_by: { id: "u2", name: "Tabitha Frye" },
  scale_reference: null,
  bcs_score: "3.5",
  comment: null,
  change_grams: "11.00",
  change_percent: "2.40",
  ...over,
});

beforeEach(() => {
  list.mockResolvedValue([
    row({ id: "w1" }),
    row({ id: "w2", grams: "458.3", weighed_on: "2026-08-05", change_grams: "-5.60", change_percent: "-1.21", bcs_score: null }),
    row({ id: "w3", grams: "463.9", weighed_on: "2026-07-24", change_grams: null, change_percent: null }),
  ]);
});

describe("the columns", () => {
  it("run Date, grams, change g, change %, BCS, scale, comment, then Performed By last", async () => {
    render(<RecordsTab testSystemId="a1" kind="weights" weightUnit="grams" />);
    const table = within(await screen.findByRole("table"));
    const headers = table.getAllByRole("columnheader").map((th) => th.textContent).filter(Boolean);
    expect(headers).toEqual([
      "Date", "Weight (g)", "Change (g)", "Change %", "BCS", "Scale Asset Number", "Comment", "Performed By",
    ]);
  });

  it("colour a gain green and a loss red, and leave the first weighing blank", async () => {
    render(<RecordsTab testSystemId="a1" kind="weights" weightUnit="grams" />);
    const table = within(await screen.findByRole("table"));
    const gain = table.getByText("+11.0 g");
    const loss = table.getByText("−5.6 g");
    expect(gain.className).toMatch(/text-emerald-700/);
    expect(loss.className).toMatch(/text-red-700/);
    expect(table.getByText("+2.40%").className).toMatch(/text-emerald-700/);
    // The earliest weighing has nothing to change from: a dash, not 0.
    const rows = table.getAllByRole("row");
    expect(within(rows[3]).getAllByText("—").length).toBeGreaterThanOrEqual(2);
    // Centred, so they can be read down the column.
    expect(gain.closest("td")!.className).toMatch(/text-center/);
  });

  it("show the weight in grams only", async () => {
    render(<RecordsTab testSystemId="a1" kind="weights" weightUnit="grams" />);
    const table = within(await screen.findByRole("table"));
    const first = table.getAllByRole("row")[1];
    expect(within(first).getByText("469.3")).toBeVisible();
    expect(within(first).queryByText("0.47")).not.toBeInTheDocument();
  });
});

describe("the popup", () => {
  it("asks In grams, Weight, Date, BCS Score, Performed By, Scale and Comment, in that order", async () => {
    render(<RecordsTab testSystemId="a1" kind="weights" weightUnit="grams" />);
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    const dialog = await screen.findByRole("dialog");
    // A field label is its first span; the checkbox label is its own text.
    const labels = Array.from(dialog.querySelectorAll("form label")).map(
      (l) => (l.querySelector(":scope > span") ?? l).textContent?.trim(),
    );
    expect(labels).toEqual([
      "In grams",
      "Weight (grams) *",
      "Date *",
      "BCS Score",
      "Performed By",
      "Scale(s) Asset Number Used",
      "Comment",
    ]);
  });

  it("offers the nine half-step BCS scores", async () => {
    render(<RecordsTab testSystemId="a1" kind="weights" weightUnit="grams" />);
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    const dialog = within(await screen.findByRole("dialog"));
    const bcs = dialog.getByLabelText("BCS Score") as HTMLSelectElement;
    expect(Array.from(bcs.options).map((o) => o.value).filter(Boolean)).toEqual([...BCS_SCORES]);
  });

  it("ticks In grams for a species weighed in grams, and the weight label follows it", async () => {
    render(<RecordsTab testSystemId="a1" kind="weights" weightUnit="grams" />);
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    const dialog = within(await screen.findByRole("dialog"));
    const inGrams = dialog.getByLabelText("In grams") as HTMLInputElement;
    expect(inGrams).toBeChecked();
    expect(dialog.getByLabelText("Weight (grams) *")).toBeVisible();
    fireEvent.click(inGrams);
    expect(dialog.getByLabelText("Weight (kg) *")).toBeVisible();
    const who = dialog.getByLabelText("Performed By") as HTMLSelectElement;
    await screen.findByRole("option", { name: "Tabitha Frye" });
    expect(who).toHaveValue("u1");
  });
});

describe("formatWeight and signed", () => {
  it("shows grams to one place and kilograms to two", () => {
    expect(formatWeight("469.3", "grams")).toBe("469.3 g");
    expect(formatWeight("469.3", "kilograms")).toBe("0.47 kg");
    expect(formatWeight("12500", "kilograms")).toBe("12.50 kg");
    expect(formatWeight(null, "grams")).toBe("");
  });

  it("signs a change and leaves zero unsigned", () => {
    expect(signed("11", " g", 1)).toBe("+11.0 g");
    expect(signed("-5.6", " g", 1)).toBe("−5.6 g");
    expect(signed("0", "%", 2)).toBe("0.00%");
    expect(signed(null, "%", 2)).toBe("");
  });
});
