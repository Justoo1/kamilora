/**
 * Recording and closing out a chain-of-custody withdrawal.
 *
 * `datetime_out` and `datetime_in` were always real, independent columns on
 * the backend's `SubstanceUsage` row — the dialogs just never offered a way
 * to enter either one, forcing both to the browser's "now" regardless of
 * when the withdrawal or return actually happened. This pins that a caller
 * can now enter both explicitly (including backdating them for after-the-fact
 * data entry), and that a dialog starts fresh — not carrying over a stale
 * value — every time it is reopened.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import SubstanceDetailPage from "@/app/(dashboard)/substance-tracker/substances/[id]/page";
import * as api from "@/lib/substance-tracker";
import * as partners from "@/lib/partners";
import { makeFullSubstance } from "@/test-fixtures/substance-tracker";
import type { SubstanceUsage } from "@/lib/substance-tracker";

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
  recordCustody: jest.fn(),
  updateCustodyRecord: jest.fn(),
  lookupStudies: jest.fn(),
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
const fetchReferenceValues = api.fetchReferenceValues as jest.Mock;
const getPartners = partners.getPartners as jest.Mock;
const recordCustody = api.recordCustody as jest.Mock;
const updateCustodyRecord = api.updateCustodyRecord as jest.Mock;
const lookupStudies = api.lookupStudies as jest.Mock;

const substance = makeFullSubstance();
const RAT = { id: "study-rat", study_number: "1126-0051", title: "28-day oral toxicity of HT-201 in rats" };

function makeUsage(overrides: Partial<SubstanceUsage> = {}): SubstanceUsage {
  return {
    id: "usage-1",
    substance_id: substance.id,
    study_id: null,
    study_number: null,
    datetime_out: "2026-05-01T10:00:00.000Z",
    starting_weight: "50.0000",
    ending_weight: null,
    datetime_in: null,
    performed_by_user_id: "user-1",
    balance_used_equipment_id: null,
    notes: null,
    amount_removed: "0.0000",
    is_open: true,
    ...overrides,
  };
}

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
  lookupStudies.mockImplementation(({ ids }: { ids?: string[] } = {}) =>
    Promise.resolve([RAT].filter((s) => ids?.includes(s.id))),
  );
});

describe("Recording a withdrawal", () => {
  it("lets the caller enter when it was withdrawn, rather than forcing 'now'", async () => {
    recordCustody.mockResolvedValue(makeUsage());
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("button", { name: /withdraw/i }));
    fireEvent.change(screen.getByLabelText(/withdrawn at/i), {
      target: { value: "2026-05-01T09:30" },
    });
    fireEvent.change(screen.getByLabelText(/^starting weight/i), {
      target: { value: "50" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^record$/i }));

    await waitFor(() => expect(recordCustody).toHaveBeenCalled());
    const [, payload] = recordCustody.mock.calls[0];
    expect(payload.starting_weight).toBe("50");
    expect(new Date(payload.datetime_out).toISOString()).toBe(
      new Date("2026-05-01T09:30").toISOString(),
    );
  });

  it("requires a return time once an ending weight is given in the same form", async () => {
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("button", { name: /withdraw/i }));
    fireEvent.change(screen.getByLabelText(/^starting weight/i), {
      target: { value: "50" },
    });
    expect(screen.getByRole("button", { name: /^record$/i })).toBeEnabled();

    fireEvent.change(screen.getByLabelText(/^ending weight/i), {
      target: { value: "40" },
    });
    const returnedAt = screen.getByLabelText(/returned at/i) as HTMLInputElement;
    expect(returnedAt).toBeEnabled();
    expect(returnedAt.value).not.toBe("");
  });

  it("sends the matching ending weight and return time together", async () => {
    recordCustody.mockResolvedValue(makeUsage({ ending_weight: "40.0000" }));
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("button", { name: /withdraw/i }));
    fireEvent.change(screen.getByLabelText(/^starting weight/i), {
      target: { value: "50" },
    });
    fireEvent.change(screen.getByLabelText(/^ending weight/i), {
      target: { value: "40" },
    });
    fireEvent.change(screen.getByLabelText(/returned at/i), {
      target: { value: "2026-05-01T11:15" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^record$/i }));

    await waitFor(() => expect(recordCustody).toHaveBeenCalled());
    const [, payload] = recordCustody.mock.calls[0];
    expect(payload.ending_weight).toBe("40");
    expect(new Date(payload.datetime_in).toISOString()).toBe(
      new Date("2026-05-01T11:15").toISOString(),
    );
  });

  it("starts the dialog fresh on each reopen, not with the last entry still in it", async () => {
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("button", { name: /withdraw/i }));
    fireEvent.change(screen.getByLabelText(/^starting weight/i), {
      target: { value: "50" },
    });
    fireEvent.click(screen.getByRole("button", { name: /cancel/i }));

    fireEvent.click(await screen.findByRole("button", { name: /withdraw/i }));
    expect(screen.getByLabelText(/^starting weight/i)).toHaveValue("");
  });
});

describe("Closing out a withdrawal", () => {
  it("lets the caller enter when it was returned, rather than forcing 'now'", async () => {
    fetchCustodyRecords.mockResolvedValue([makeUsage()]);
    updateCustodyRecord.mockResolvedValue(makeUsage({ ending_weight: "45.0000" }));
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Usage" }));
    fireEvent.click(await screen.findByRole("button", { name: /^return$/i }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/^ending weight/i), {
      target: { value: "45" },
    });
    fireEvent.change(within(dialog).getByLabelText(/returned at/i), {
      target: { value: "2026-05-02T08:00" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: /^return$/i }));

    await waitFor(() => expect(updateCustodyRecord).toHaveBeenCalled());
    const [, , payload] = updateCustodyRecord.mock.calls[0];
    expect(payload.ending_weight).toBe("45");
    expect(new Date(payload.datetime_in).toISOString()).toBe(
      new Date("2026-05-02T08:00").toISOString(),
    );
  });

  it("will not submit a return with no time entered", async () => {
    fetchCustodyRecords.mockResolvedValue([makeUsage()]);
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Usage" }));
    fireEvent.click(await screen.findByRole("button", { name: /^return$/i }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/^ending weight/i), {
      target: { value: "45" },
    });
    fireEvent.change(within(dialog).getByLabelText(/returned at/i), {
      target: { value: "" },
    });

    expect(within(dialog).getByRole("button", { name: /^return$/i })).toBeDisabled();
    expect(updateCustodyRecord).not.toHaveBeenCalled();
  });
});

describe("Tagging a withdrawal with a study", () => {
  it("offers no study at all when none is linked", async () => {
    fetchSubstance.mockResolvedValue({ ...substance, study_ids: [] });
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("button", { name: /withdraw/i }));
    const select = (await screen.findByLabelText(
      /^study$/i,
    )) as HTMLSelectElement;
    expect(select.options).toHaveLength(1);
    expect(select.options[0]).toHaveTextContent("No particular study");
    expect(
      screen.getByText(/link this substance to a study first/i),
    ).toBeInTheDocument();
  });

  it("offers the substance's own linked studies, and sends the one picked", async () => {
    fetchSubstance.mockResolvedValue({ ...substance, study_ids: [RAT.id] });
    recordCustody.mockResolvedValue(makeUsage({ study_id: RAT.id }));
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("button", { name: /withdraw/i }));
    const select = (await screen.findByLabelText(
      /^study$/i,
    )) as HTMLSelectElement;
    await waitFor(() => expect(select.options).toHaveLength(2));
    fireEvent.change(select, { target: { value: RAT.id } });
    fireEvent.change(screen.getByLabelText(/^starting weight/i), {
      target: { value: "50" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^record$/i }));

    await waitFor(() => expect(recordCustody).toHaveBeenCalled());
    expect(recordCustody.mock.calls[0][1].study_id).toBe(RAT.id);
  });

  it("defaults to no study — a draw doesn't have to belong to one", async () => {
    fetchSubstance.mockResolvedValue({ ...substance, study_ids: [RAT.id] });
    recordCustody.mockResolvedValue(makeUsage());
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("button", { name: /withdraw/i }));
    fireEvent.change(screen.getByLabelText(/^starting weight/i), {
      target: { value: "50" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^record$/i }));

    await waitFor(() => expect(recordCustody).toHaveBeenCalled());
    expect(recordCustody.mock.calls[0][1].study_id).toBeUndefined();
  });

  it("shows which study a past withdrawal was tagged with, in the custody table", async () => {
    fetchSubstance.mockResolvedValue({ ...substance, study_ids: [RAT.id] });
    fetchCustodyRecords.mockResolvedValue([makeUsage({ study_id: RAT.id })]);
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Usage" }));
    expect(
      await screen.findByText(`${RAT.study_number} — ${RAT.title}`),
    ).toBeInTheDocument();
  });

  it("still shows the study on a withdrawal whose study was since unbooked", async () => {
    // Unbooking only removes the join row (Projects' own side); it must
    // not erase which study a past withdrawal was actually recorded against.
    fetchSubstance.mockResolvedValue({ ...substance, study_ids: [] });
    fetchCustodyRecords.mockResolvedValue([makeUsage({ study_id: RAT.id })]);
    render(<SubstanceDetailPage params={params} />);

    fireEvent.click(await screen.findByRole("tab", { name: "Usage" }));
    expect(
      await screen.findByText(`${RAT.study_number} — ${RAT.title}`),
    ).toBeInTheDocument();
    expect(lookupStudies).toHaveBeenCalledWith(
      expect.objectContaining({ ids: [RAT.id] }),
    );
  });
});
