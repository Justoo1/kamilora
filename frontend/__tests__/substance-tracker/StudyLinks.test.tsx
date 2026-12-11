/**
 * A substance's studies, set where Odoo set them: on the substance (2026-10-11).
 * Before, the substance page said links were "managed from the study's own Test
 * Substances tab", that tab was read-only, and nothing could link a substance,
 * so the Formulation Sheet printed empty. The substance page edits them and the
 * Register form takes them, pre-filled when opened from a study.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import SubstanceDetailPage from "@/app/(dashboard)/substance-tracker/substances/[id]/page";
import NewSubstancePage from "@/app/(dashboard)/substance-tracker/substances/new/page";
import * as api from "@/lib/substance-tracker";
import * as partners from "@/lib/partners";
import { makeFullSubstance } from "@/test-fixtures/substance-tracker";

jest.mock("@/lib/substance-tracker", () => ({
  ...jest.requireActual("@/lib/substance-tracker"),
  fetchSubstance: jest.fn(),
  fetchCustodyRecords: jest.fn(),
  fetchSubstanceLabel: jest.fn(),
  fetchSubstanceLabelBlob: jest.fn(),
  updateSubstance: jest.fn(),
  createSubstance: jest.fn(),
  fetchReferenceValues: jest.fn(),
  lookupStudies: jest.fn(),
}));

jest.mock("@/lib/partners", () => ({
  ...jest.requireActual("@/lib/partners"),
  getPartners: jest.fn(),
  getPartner: jest.fn(),
}));

jest.mock("@/components/shared/PermissionGate", () => ({
  PermissionGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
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


let search = new URLSearchParams();
const push = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: () => "/substance-tracker/substances",
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useSearchParams: () => search,
}));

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
          { app_name: "substance_tracker", permissions: ["read", "create", "update", "archive", "record_custody"] },
        ],
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

const RAT = { id: "study-rat", study_number: "1126-0051", title: "28-day oral toxicity of HT-201 in rats" };
const DOG = { id: "study-dog", study_number: "1126-0042", title: "Dog cardiac safety" };

const params = Object.assign(
  Promise.resolve({ id: "22222222-2222-2222-2222-222222222222" }),
  { status: "fulfilled" as const, value: { id: "22222222-2222-2222-2222-222222222222" } },
);

const substance = { ...makeFullSubstance(), study_ids: [RAT.id] };

beforeEach(() => {
  jest.clearAllMocks();
  search = new URLSearchParams();
  (api.fetchSubstance as jest.Mock).mockResolvedValue(substance);
  (api.fetchCustodyRecords as jest.Mock).mockResolvedValue([]);
  (api.fetchSubstanceLabel as jest.Mock).mockResolvedValue({ barcode: substance.barcode, number: substance.number });
  (api.fetchReferenceValues as jest.Mock).mockResolvedValue([]);
  (api.updateSubstance as jest.Mock).mockResolvedValue({ ...substance, version: substance.version + 1 });
  (api.createSubstance as jest.Mock).mockResolvedValue({ ...substance, id: "new-substance" });
  (partners.getPartners as jest.Mock).mockResolvedValue({ items: [], total: 0, page: 1, size: 20, pages: 1 });
  (api.lookupStudies as jest.Mock).mockImplementation(({ q, ids }: { q?: string; ids?: string[] }) => {
    const all = [RAT, DOG];
    if (ids) return Promise.resolve(all.filter((s) => ids.includes(s.id)));
    return Promise.resolve(all.filter((s) => !q || `${s.study_number} ${s.title}`.toLowerCase().includes(q.toLowerCase())));
  });
});

describe("the substance page", () => {
  it("names the linked studies and offers no picker until Edit", async () => {
    render(<SubstanceDetailPage params={params} />);
    const linked = await screen.findByRole("list", { name: "Linked studies" });
    expect(await screen.findByText(`${RAT.study_number} · ${RAT.title}`)).toBeInTheDocument();
    expect(linked).toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/Add a study/)).not.toBeInTheDocument();
    expect(screen.queryByText(/managed from the study/)).not.toBeInTheDocument();
  });

  it("adds a study under Edit and saves the whole set", async () => {
    render(<SubstanceDetailPage params={params} />);
    await screen.findByText(`${RAT.study_number} · ${RAT.title}`);
    fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));

    const picker = screen.getByPlaceholderText(/Add a study/);
    fireEvent.focus(picker);
    fireEvent.change(picker, { target: { value: "dog" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: `${DOG.study_number} · ${DOG.title}` }));
    expect(await screen.findByText(/unsaved changes/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
    await waitFor(() =>
      expect(api.updateSubstance).toHaveBeenCalledWith(substance.id, {
        study_ids: [RAT.id, DOG.id],
        expected_version: substance.version,
      }),
    );
  });

  it("removes a study with its ×", async () => {
    render(<SubstanceDetailPage params={params} />);
    await screen.findByText(`${RAT.study_number} · ${RAT.title}`);
    fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
    fireEvent.click(screen.getByRole("button", { name: `Remove ${RAT.study_number} · ${RAT.title}` }));
    expect(await screen.findByText("No studies linked.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
    await waitFor(() =>
      expect(api.updateSubstance).toHaveBeenCalledWith(substance.id, {
        study_ids: [],
        expected_version: substance.version,
      }),
    );
  });
});

describe("the Register form", () => {
  it("arrives linked to the study it was opened from, and sends it", async () => {
    search = new URLSearchParams(`study_id=${RAT.id}`);
    render(<NewSubstancePage />);
    expect(await screen.findByText(`${RAT.study_number} · ${RAT.title}`)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("e.g. Sodium chloride"), { target: { value: "0.5% methylcellulose" } });
    fireEvent.click(screen.getByRole("button", { name: "Register substance" }));
    await waitFor(() =>
      expect(api.createSubstance).toHaveBeenCalledWith(expect.objectContaining({ study_ids: [RAT.id] })),
    );
  });

  it("links no study unless one is picked", async () => {
    render(<NewSubstancePage />);
    expect(await screen.findByText("No studies linked.")).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("e.g. Sodium chloride"), { target: { value: "Saline" } });
    fireEvent.click(screen.getByRole("button", { name: "Register substance" }));
    await waitFor(() => expect(api.createSubstance).toHaveBeenCalledWith(expect.objectContaining({ study_ids: [] })));
  });
});
