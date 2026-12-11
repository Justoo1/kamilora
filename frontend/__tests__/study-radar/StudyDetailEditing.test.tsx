/**
 * Editing a study's fields from the detail page.
 *
 * The API has always accepted these; the page only offered the title and the
 * reference number, so the sponsor, the client and every person on the study
 * were effectively read-only.
 *
 * The behaviour worth pinning beyond "it saves" is that only what actually
 * changed is sent: resending an unchanged field would manufacture an audit
 * entry for an edit nobody made.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import StudyDetailPage from "@/app/(dashboard)/study-radar/studies/[id]/page";
import * as products from "@/lib/products";
import * as sales from "@/lib/sales";
import * as api from "@/lib/study-radar";
import * as directory from "@/lib/user-directory";
import { makeFullStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchStudy: jest.fn(),
  listPartnerOptions: jest.fn(),
  fetchTransitions: jest.fn(),
  fetchStudyNumberPreview: jest.fn(),
  fetchReferenceValues: jest.fn(),
  fetchSpeciesStrains: jest.fn(),
  fetchStudySignatures: jest.fn(),
  fetchChangeOrders: jest.fn(),
  updateStudy: jest.fn(),
  addStudyContributor: jest.fn(),
  removeStudyContributor: jest.fn(),
  fetchStudySubstances: jest.fn(),
  searchLinkableSubstances: jest.fn(),
  linkStudySubstance: jest.fn(),
  unlinkStudySubstance: jest.fn(),
}));

jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: jest.fn(),
}));

jest.mock("@/lib/chatter", () => ({
  ...jest.requireActual("@/lib/chatter"),
  getThread: jest.fn().mockResolvedValue([]),
  getFollowers: jest.fn().mockResolvedValue([]),
  postMessage: jest.fn(),
  addFollower: jest.fn(),
  removeFollower: jest.fn(),
}));

jest.mock("@/lib/sales", () => ({
  ...jest.requireActual("@/lib/sales"),
  fetchSaleOrders: jest.fn(),
  getSaleOrder: jest.fn(),
}));

jest.mock("@/lib/products", () => ({
  ...jest.requireActual("@/lib/products"),
  fetchUoMs: jest.fn(),
}));

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
}));

function makeOrder(overrides: Record<string, unknown> = {}) {
  return {
    id: "order-1",
    name: "SO0007",
    state: "sale",
    partner_id: "partner-1",
    partner_name: "Acme Pharma",
    date_order: "2026-01-15",
    validity_date: null,
    is_locked: false,
    note: null,
    amount_untaxed: "120000.00",
    amount_tax: "5000.00",
    amount_total: "125000.00",
    currency: "USD",
    invoice_status: "nothing",
    invoice_id: null,
    invoice_number: null,
    salesperson_id: null,
    salesperson_name: null,
    lines: [],
    ...overrides,
  };
}

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "coordinator@test.com",
        full_name: "Test Coordinator",
        is_admin: false,
        active: true,
        email_verified: true,
        is_locked: false,
        last_login: null,
        profile: null,
        groups: [
          {
            app_name: "study_radar",
            permissions: ["read", "update", "view_financials", "manage_substances"],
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

const study = makeFullStudy();

/**
 * Next hands the page a promise and the page reads it with `use()`. A plain
 * `Promise.resolve` suspends on its first read, and there is no Suspense
 * boundary above a page in these tests, so the first render would come back
 * empty. React reads an already-settled thenable synchronously instead, which
 * is what the framework passes in production once the params are known.
 */
const params = Object.assign(Promise.resolve({ id: study.id }), {
  status: "fulfilled" as const,
  value: { id: study.id },
});

const fetchStudy = api.fetchStudy as jest.Mock;
const updateStudy = api.updateStudy as jest.Mock;

/** The header Save, which is the first one on the page. */
function headerSave(): HTMLElement {
  return screen.getAllByRole("button", { name: /^save$/i })[0];
}

/** The Study Details panel, which is what the page opens on. */
async function studyDetailsPanel(): Promise<HTMLElement> {
  return (await screen.findByText("Details")).closest("div")!.parentElement!;
}

/** Wait for a picker's async options to arrive. Choosing before they land picks
 *  nothing, and the test then passes or fails on timing. */
async function picker(label: RegExp): Promise<HTMLSelectElement> {
  const select = (await screen.findByLabelText(label)) as HTMLSelectElement;
  await waitFor(() =>
    expect(select.querySelectorAll("option").length).toBeGreaterThan(1),
  );
  return select;
}

beforeEach(() => {
  jest.clearAllMocks();
  fetchStudy.mockResolvedValue(study);
  (api.fetchTransitions as jest.Mock).mockResolvedValue([]);
  (api.fetchStudyNumberPreview as jest.Mock).mockResolvedValue(null);
  (api.fetchReferenceValues as jest.Mock).mockResolvedValue([
    { id: "agency-1", domain: "agency", code: "fda", label: "FDA", sequence: 1, is_active: true },
    { id: "species-1", domain: "species", code: "dog", label: "Dog", sequence: 1, is_active: true },
    { id: "code-1", domain: "study_code", code: "glp", label: "GLP", sequence: 1, is_active: true },
  ]);
  (api.fetchSpeciesStrains as jest.Mock).mockResolvedValue([
    { id: "strain-1", species_id: "species-1", code: "beagle", label: "Beagle", sequence: 1, is_active: true },
  ]);
  (api.fetchStudySignatures as jest.Mock).mockResolvedValue([]);
  (directory.listUserDirectory as jest.Mock).mockResolvedValue([
    { id: "user-2", email: "director@test.com", full_name: "Dana Director", active: true },
    { id: "user-3", email: "tech@test.com", full_name: "Tom Technician", active: true },
  ]);
  // Client and Sponsor choices come from Projects under its own read
  // right, not from Partners: opening a study needs no Partners right.
  (api.listPartnerOptions as jest.Mock).mockResolvedValue([
    { id: "partner-1", name: "Acme Pharma" },
    { id: "partner-2", name: "Beta Biotech" },
  ]);
  (sales.fetchSaleOrders as jest.Mock).mockResolvedValue({
    items: [
      makeOrder(),
      makeOrder({
        id: "order-2",
        name: "SO0011",
        partner_id: "partner-2",
        partner_name: "Beta Biotech",
        amount_total: "80000.00",
      }),
    ],
    total: 2,
    page: 1,
    size: 100,
    pages: 1,
  });
  (sales.getSaleOrder as jest.Mock).mockResolvedValue(makeOrder());
  (api.fetchStudySubstances as jest.Mock).mockResolvedValue([]);
  (api.searchLinkableSubstances as jest.Mock).mockResolvedValue([]);
  (products.fetchUoMs as jest.Mock).mockResolvedValue({
    items: [{ id: "uom-mg", name: "mg" }],
    total: 1,
    page: 1,
    size: 20,
    pages: 1,
  });
  updateStudy.mockResolvedValue({ ...study, version: study.version + 1 });
});

describe("Study detail — editing", () => {
  it("offers the people and partner fields, not just the title", async () => {
    render(<StudyDetailPage params={params} />);

    expect(await screen.findByLabelText(/^sponsor$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^client$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^study director$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^study coordinator$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^lead technician$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^salesperson$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^agency$/i)).toBeInTheDocument();
  });

  it("offers only people who can still log in", async () => {
    // A study director who cannot act on the study records accountability that
    // does not exist.
    render(<StudyDetailPage params={params} />);
    await picker(/^study director$/i);
    expect(directory.listUserDirectory).toHaveBeenCalledWith({ activeOnly: true });
  });

  it("saves an unregulated change straight through", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^study coordinator$/i), {
      target: { value: "user-3" },
    });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(updateStudy.mock.calls[0][0]).toBe(study.id);
    expect(updateStudy.mock.calls[0][1]).toEqual(
      expect.objectContaining({ study_coordinator_id: "user-3" }),
    );
  });

  it("saves a partner change", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^sponsor$/i), {
      target: { value: "partner-2" },
    });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(updateStudy.mock.calls[0][1].sponsor_id).toBe("partner-2");
  });

  it("sends only what changed", async () => {
    // Resending an unchanged field would manufacture an audit entry for an edit
    // nobody made.
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^study coordinator$/i), {
      target: { value: "user-3" },
    });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    const payload = updateStudy.mock.calls[0][1];
    expect(payload).not.toHaveProperty("title");
    expect(payload).not.toHaveProperty("sponsor_id");
    expect(payload).not.toHaveProperty("is_glp");
    expect(payload).not.toHaveProperty("design");
  });

  it("sends the version it loaded, so a concurrent edit is a conflict", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^study coordinator$/i), {
      target: { value: "user-3" },
    });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(updateStudy.mock.calls[0][1].expected_version).toBe(study.version);
  });

  it("clears a field back to nothing", async () => {
    fetchStudy.mockResolvedValue({ ...study, study_coordinator_id: "user-3" });
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^study coordinator$/i), {
      target: { value: "" },
    });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    // "" is how a blank select reads; the API wants null.
    expect(updateStudy.mock.calls[0][1].study_coordinator_id).toBeNull();
  });

  it("has nothing to save until something moves", async () => {
    render(<StudyDetailPage params={params} />);
    await picker(/^study coordinator$/i);
    expect(headerSave()).toBeDisabled();
  });

  // ── No reason prompt ───────────────────────────────────────────────────────
  //
  // The GLP flag and the Study Director used to open a "Reason for change"
  // dialog before saving, because the API refused them without one. Study
  // operations asked for it to go: both are corrected routinely while a study
  // is being set up, and a box demanded on every such edit is answered with
  // "update", which is worse evidence than no box at all. The change is still
  // audited either way -- what went is the interruption.

  it("saves the study director without asking why", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^study director$/i), {
      target: { value: "user-2" },
    });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(screen.queryByText("Reason for change")).not.toBeInTheDocument();
    expect(updateStudy.mock.calls[0][1]).toEqual(
      expect.objectContaining({ study_director_id: "user-2" }),
    );
    expect(updateStudy.mock.calls[0][1].reason).toBeUndefined();
  });

  it("saves the GLP flag without asking why", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByLabelText(/glp study/i));
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(screen.queryByText("Reason for change")).not.toBeInTheDocument();
    // The fixture study is GLP, so the click turns it off.
    expect(updateStudy.mock.calls[0][1].is_glp).toBe(false);
  });

  it("does not warn that any field needs a reason", async () => {
    render(<StudyDetailPage params={params} />);
    await picker(/^study director$/i);
    expect(screen.queryByText(/needs a reason/i)).not.toBeInTheDocument();
  });

  it("saves both at once, still without asking", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^study director$/i), {
      target: { value: "user-2" },
    });
    fireEvent.click(screen.getByLabelText(/glp study/i));
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalledTimes(1));
    expect(screen.queryByText("Reason for change")).not.toBeInTheDocument();
  });

  // ── The sale order's part in it ────────────────────────────────────────────

  it("says the client came from the order, and can still be changed", async () => {
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    render(<StudyDetailPage params={params} />);

    expect(
      await screen.findByText(/taken from the sale order; change it if billing differs/i),
    ).toBeInTheDocument();
    expect(await picker(/^client$/i)).toBeEnabled();
  });

  it("does not mention an order when there is none", async () => {
    render(<StudyDetailPage params={params} />);
    await screen.findByLabelText(/^client$/i);
    expect(
      screen.queryByText(/taken from the sale order/i),
    ).not.toBeInTheDocument();
  });

  // ── The tabs ───────────────────────────────────────────────────────────────
  //
  // These render each panel rather than only checking the tab button, because
  // the failure worth catching is a tab that highlights while its panel shows
  // nothing. (The CSS version of that -- a panel laid out at zero height -- is
  // invisible to jsdom, which has no layout engine. The height chain it came
  // from is gone: the page is `min-h-full` and the panel is in normal flow.)

  it("opens on Study Details", async () => {
    render(<StudyDetailPage params={params} />);
    const panel = await studyDetailsPanel();
    expect(within(panel).getByText("Details")).toBeInTheDocument();
    expect(within(panel).getByText("Client / Personnel")).toBeInTheDocument();
  });

  it("shows each tab's panel when it is picked", async () => {
    render(<StudyDetailPage params={params} />);
    await studyDetailsPanel();

    fireEvent.click(screen.getByRole("tab", { name: "Sales Info" }));
    expect(await screen.findByText(/has no sale order attached/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Test Substances" }));
    expect(
      await screen.findByText(/nothing booked onto this study yet/i),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Activity & Audit" }));
    // The thread is headed with the Chatter's own title, as on every record.
    expect(await screen.findByText("Audit Trail")).toBeInTheDocument();
  });

  it("marks the open tab as selected, and only it", async () => {
    render(<StudyDetailPage params={params} />);
    await studyDetailsPanel();

    fireEvent.click(screen.getByRole("tab", { name: "Sales Info" }));
    const selected = screen
      .getAllByRole("tab")
      .filter((tab) => tab.getAttribute("aria-selected") === "true");
    expect(selected.map((tab) => tab.textContent)).toEqual(["Sales Info"]);
  });

  it("leaves the header form in place while a tab is open", async () => {
    // The header and the tabs are one page, not two screens. Salesperson is
    // one of the few fields the legacy screen keeps in the header rather than
    // a tab, so it stays mounted regardless of which tab is open — an edit
    // there should survive looking something up below.
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^salesperson$/i), {
      target: { value: "user-3" },
    });
    fireEvent.click(screen.getByRole("tab", { name: "Sales Info" }));
    await screen.findByText(/has no sale order attached/i);

    expect(
      (screen.getByLabelText(/^salesperson$/i) as HTMLSelectElement).value,
    ).toBe("user-3");
    expect(headerSave()).toBeEnabled();
  });

  it("keeps an edit to a tab-hosted field after switching away and back", async () => {
    // Study Coordinator lives inside the Study Details tab now, not the
    // header, so switching tabs unmounts its <select> — but the edit lives in
    // page state, not the DOM, and must not be lost when the field remounts.
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^study coordinator$/i), {
      target: { value: "user-3" },
    });
    fireEvent.click(screen.getByRole("tab", { name: "Sales Info" }));
    await screen.findByText(/has no sale order attached/i);
    fireEvent.click(screen.getByRole("tab", { name: "Study Details" }));

    expect((await picker(/^study coordinator$/i)).value).toBe("user-3");
    expect(headerSave()).toBeEnabled();
  });

  // ── The sale order ─────────────────────────────────────────────────────────
  //
  // Changing it is not a relabelling: the client and the agreed value are
  // derived from the order, so a swap moves money. The page says which figures
  // before the save rather than after.

  it("asks the API for confirmed, study-sale orders only", async () => {
    // A draft quotation's value and even its customer can still change; a
    // plain order carries no Invoice Schedule to build a billing schedule
    // from, and must not be pickable here by accident.
    render(<StudyDetailPage params={params} />);
    await picker(/order reference/i);
    expect(sales.fetchSaleOrders).toHaveBeenCalledWith(
      expect.objectContaining({ state: "sale", study_sale: true }),
    );
  });

  it("shows the order the study is on", async () => {
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    render(<StudyDetailPage params={params} />);
    expect((await picker(/order reference/i)).value).toBe("order-1");
  });

  it("saves a change of order", async () => {
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/order reference/i), { target: { value: "order-2" } });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(updateStudy.mock.calls[0][1].sale_order_id).toBe("order-2");
  });

  it("says what the new order will derive, before the save", async () => {
    // Discovering a changed base value on the accounting tab afterwards is the
    // version of this that generates support tickets.
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/order reference/i), { target: { value: "order-2" } });
    const notice = await screen.findByText(/on save the client becomes/i);
    expect(notice).toHaveTextContent("Beta Biotech");
    expect(notice).toHaveTextContent("$80,000.00");
  });

  it("detaches the order when it is cleared", async () => {
    // A link that can only ever be replaced, never removed, leaves a
    // mis-attachment on the record with no way back.
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/order reference/i), { target: { value: "" } });
    expect(
      await screen.findByText(/on save the order is detached/i),
    ).toBeInTheDocument();

    fireEvent.click(headerSave());
    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    // Explicitly null, not omitted: the API treats "not sent" and "sent as
    // null" as different requests, and only the second one detaches.
    expect(updateStudy.mock.calls[0][1].sale_order_id).toBeNull();
  });

  it("says detaching leaves the figures alone", async () => {
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/order reference/i), { target: { value: "" } });
    expect(
      await screen.findByText(/the client and the agreed value stay as they are/i),
    ).toBeInTheDocument();
  });

  it("keeps an explicit client alongside a new order", async () => {
    // The override has to survive the swap, or correcting the order silently
    // undoes the billing arrangement.
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/order reference/i), { target: { value: "order-2" } });
    fireEvent.change(await picker(/^client$/i), {
      target: { value: "partner-1" },
    });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(updateStudy.mock.calls[0][1]).toEqual(
      expect.objectContaining({
        sale_order_id: "order-2",
        client_id: "partner-1",
      }),
    );
  });

  it("does not warn about an order nobody touched", async () => {
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    render(<StudyDetailPage params={params} />);

    await picker(/order reference/i);
    expect(screen.queryByText(/on save the/i)).not.toBeInTheDocument();
    expect(
      screen.getByText(/the client and the agreed value came from this order/i),
    ).toBeInTheDocument();
  });

  it("changing the order needs no reason", async () => {
    // It is not in the backend's regulated set, and prompting for everything is
    // how "update" becomes the reason on every row.
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/order reference/i), { target: { value: "order-2" } });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(screen.queryByText("Reason for change")).not.toBeInTheDocument();
    expect(updateStudy.mock.calls[0][1].reason).toBeUndefined();
  });

  // ── Study Details classification ──────────────────────────────────────────
  //
  // These fields used to be plain read-only text; the API always accepted
  // them, the page just never offered the picker.

  it("offers the classification fields as editable pickers", async () => {
    render(<StudyDetailPage params={params} />);
    expect(await screen.findByLabelText(/^species$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^study number code$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^species count$/i)).toBeInTheDocument();
  });

  it("saves a classification edit under `design`, not top-level", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^species$/i), { target: { value: "species-1" } });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    const payload = updateStudy.mock.calls[0][1];
    expect(payload.design).toEqual(expect.objectContaining({ species_id: "species-1" }));
    expect(payload).not.toHaveProperty("species_id");
  });

  it("re-scopes the strain picker to whichever species is in the draft, not the saved one", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await picker(/^species$/i), { target: { value: "species-1" } });

    await waitFor(() => expect(api.fetchSpeciesStrains).toHaveBeenCalledWith(
      expect.objectContaining({ species_id: "species-1" }),
    ));
    expect(await picker(/^strain$/i)).toHaveTextContent("Beagle");
  });

  it("saves the study count as a number, not a string", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await screen.findByLabelText(/^species count$/i), {
      target: { value: "12" },
    });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    expect(updateStudy.mock.calls[0][1].design).toEqual(
      expect.objectContaining({ species_count: 12 }),
    );
  });

  it("saves External Study Director as its own field, not under design", async () => {
    // It's free text about someone at the sponsor's organisation, not a
    // `users` link — the legacy schema this was ported from keeps it separate
    // from the study's own classification.
    render(<StudyDetailPage params={params} />);

    fireEvent.change(await screen.findByLabelText(/external study director/i), {
      target: { value: "Dr. Jane Okafor" },
    });
    fireEvent.click(headerSave());

    await waitFor(() => expect(updateStudy).toHaveBeenCalled());
    const payload = updateStudy.mock.calls[0][1];
    expect(payload.external_study_director).toBe("Dr. Jane Okafor");
    expect(payload).not.toHaveProperty("design");
  });

  // On-Time Reporting: the tab is held back for a future version at the
  // user's request (2026-11-01) — see HIDDEN_TABS in StudyDetailTabs.tsx.
  // Its panel and the coverage for it return together when the tab does.

  // ── Sales Info ───────────────────────────────────────────────────────────
  //
  // The legacy page's order-line mirror was always read-only — real editing
  // happened on the order itself — and its invoice schedule lives on the
  // Accounting tab here, not duplicated on this one.

  it("mirrors the linked order's line items, read-only", async () => {
    fetchStudy.mockResolvedValue({ ...study, sale_order_id: "order-1" });
    (sales.getSaleOrder as jest.Mock).mockResolvedValue(
      makeOrder({
        lines: [
          {
            id: "line-1",
            sequence: 10,
            product_id: null,
            description: "In-life phase",
            qty: "1",
            price_unit: "50000.00",
            discount: "0",
            price_subtotal: "50000.00",
            price_tax: "0",
            price_total: "50000.00",
            changes_note: null,
            product_uom_id: null,
            taxes: [],
          },
        ],
      }),
    );
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Sales Info" }));
    expect(await screen.findByText("In-life phase")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open order/i })).toHaveAttribute(
      "href",
      "/sales/order-1",
    );
  });

  it("says there is no order to show when none is attached", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Sales Info" }));
    expect(
      await screen.findByText(/has no sale order attached/i),
    ).toBeInTheDocument();
  });

  // ── Change Orders ────────────────────────────────────────────────────────
  //
  // Real create/approve/cancel/delete lives here now, not folded into
  // Accounting — see `ChangeOrdersPanel.test.tsx` for the full behaviour.
  // What's worth pinning from the study page itself is just that this tab
  // reaches the real panel, gated the same way Accounting is.

  it("lists the study's change orders", async () => {
    (api.fetchChangeOrders as jest.Mock).mockResolvedValue([
      { id: "co-1", study_id: study.id, name: "Extra recovery group", total_value: "5000.00", status: "draft", approved_by_id: null, approved_at: null, notes: null, version: 1, lines: [] },
      { id: "co-2", study_id: study.id, name: "Additional dose group", total_value: "8000.00", status: "approved", approved_by_id: "user-2", approved_at: "2026-02-01T00:00:00Z", notes: null, version: 1, lines: [] },
    ]);
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Change Orders" }));
    expect(await screen.findByText("Extra recovery group")).toBeInTheDocument();
    expect(screen.getByText("Additional dose group")).toBeInTheDocument();
  });

  it("says none raised, rather than showing an empty table", async () => {
    (api.fetchChangeOrders as jest.Mock).mockResolvedValue([]);
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Change Orders" }));
    expect(
      await screen.findByText(/none raised\. a draft moves no money/i),
    ).toBeInTheDocument();
  });

  // ── Test Substances ──────────────────────────────────────────────────────
  //
  // A substance is one-to-many to study: this tab books an EXISTING Substance
  // Tracker register row onto the study rather than creating one, through
  // Projects' own `manage_substances` verb — never a second place to
  // create a substance or edit its custody log.

  function substanceItem(overrides: Record<string, unknown> = {}) {
    return {
      id: "sub-1",
      kind: "test_article",
      number: "TA-2601",
      barcode: "1234567890123",
      name: "Compound X",
      name_ref_id: null,
      dea_schedule: null,
      batch_lot_number: null,
      date_received: null,
      expiration_date: "2027-01-01",
      storage_location_id: null,
      amount_received: "100.0000",
      amount_received_unit_id: "uom-mg",
      is_active: true,
      version: 1,
      amount_used: "0",
      ...overrides,
    };
  }

  it("lists the substances booked onto this study", async () => {
    (api.fetchStudySubstances as jest.Mock).mockResolvedValue([substanceItem()]);
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Test Substances" }));
    expect(await screen.findByText("Compound X")).toBeInTheDocument();
    expect(screen.getByText("Test Article")).toBeInTheDocument();
    expect(api.fetchStudySubstances).toHaveBeenCalledWith(study.id);
    expect(screen.getByRole("link", { name: /open →/i })).toHaveAttribute(
      "href",
      "/substance-tracker/substances/sub-1",
    );
  });

  it("says nothing is booked onto this study yet, rather than showing an empty table", async () => {
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Test Substances" }));
    expect(
      await screen.findByText(/nothing booked onto this study yet/i),
    ).toBeInTheDocument();
  });

  it("shows how much of the substance this study has used, with its unit", async () => {
    (api.fetchStudySubstances as jest.Mock).mockResolvedValue([
      substanceItem({ amount_used: "12.5000" }),
    ]);
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Test Substances" }));
    expect(await screen.findByText("12.5000 mg")).toBeInTheDocument();
  });

  it("says nothing used, rather than a zero amount with no unit", async () => {
    (api.fetchStudySubstances as jest.Mock).mockResolvedValue([
      substanceItem({ amount_used: "0" }),
    ]);
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Test Substances" }));
    await screen.findByText("Compound X");
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
    expect(screen.queryByText(/^0 ?mg$/)).not.toBeInTheDocument();
  });

  it("searches the register, excluding what's already linked, and books a pick", async () => {
    (api.searchLinkableSubstances as jest.Mock).mockResolvedValue([
      substanceItem({ id: "sub-2", name: "Sodium chloride", number: "RG-0099" }),
    ]);
    (api.linkStudySubstance as jest.Mock).mockResolvedValue(
      substanceItem({ id: "sub-2", name: "Sodium chloride", number: "RG-0099" }),
    );
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Test Substances" }));
    fireEvent.click(await screen.findByRole("button", { name: /link a substance/i }));

    fireEvent.change(
      await screen.findByPlaceholderText(/search by number, name, lot or barcode/i),
      { target: { value: "Sodium" } },
    );

    await waitFor(() =>
      expect(api.searchLinkableSubstances).toHaveBeenCalledWith(study.id, "Sodium"),
    );
    fireEvent.click(await screen.findByText("Sodium chloride"));

    await waitFor(() =>
      expect(api.linkStudySubstance).toHaveBeenCalledWith(study.id, "sub-2"),
    );
  });

  it("lets a caller unbook a substance, after confirming", async () => {
    (api.fetchStudySubstances as jest.Mock).mockResolvedValue([substanceItem()]);
    (api.unlinkStudySubstance as jest.Mock).mockResolvedValue(undefined);
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Test Substances" }));
    fireEvent.click(await screen.findByRole("button", { name: /^unbook$/i }));

    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: /^unbook$/i }));

    await waitFor(() =>
      expect(api.unlinkStudySubstance).toHaveBeenCalledWith(study.id, "sub-1"),
    );
  });

  // ── Study Contributors ───────────────────────────────────────────────────
  //
  // A role-typed person on a study beyond the four named fields above. Add
  // and remove post immediately, through their own endpoints, rather than
  // riding the page's draft/Save flow for the study's own columns.

  it("lets a caller add a contributor", async () => {
    (api.addStudyContributor as jest.Mock).mockResolvedValue({
      id: "contrib-1",
      study_id: study.id,
      user_id: "user-2",
      contribution: "In-life observations",
      contributor_type_id: null,
      show_on_mss: false,
    });
    render(<StudyDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("button", { name: /add a line/i }));
    fireEvent.change(await picker(/^person$/i), { target: { value: "user-2" } });
    fireEvent.change(screen.getByLabelText(/^contribution$/i), {
      target: { value: "In-life observations" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^add$/i }));

    await waitFor(() => expect(api.addStudyContributor).toHaveBeenCalled());
    expect(api.addStudyContributor).toHaveBeenCalledWith(study.id, {
      user_id: "user-2",
      contribution: "In-life observations",
      contributor_type_id: null,
      show_on_mss: false,
    });
  });

  it("lets a caller remove a contributor, after confirming", async () => {
    fetchStudy.mockResolvedValue({
      ...study,
      contributors: [
        {
          id: "contrib-1",
          study_id: study.id,
          user_id: "user-2",
          contribution: "QA review",
          contributor_type_id: null,
          show_on_mss: false,
        },
      ],
    });
    (api.removeStudyContributor as jest.Mock).mockResolvedValue(undefined);
    render(<StudyDetailPage params={params} />);

    expect(
      await screen.findByRole("cell", { name: "Dana Director" }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^remove$/i }));

    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: /^remove$/i }));

    await waitFor(() =>
      expect(api.removeStudyContributor).toHaveBeenCalledWith(
        study.id,
        "contrib-1",
      ),
    );
  });
});
