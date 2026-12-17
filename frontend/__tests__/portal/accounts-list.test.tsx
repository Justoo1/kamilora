/**
 * Family accounts (`/school/portal/accounts`) against a mocked data layer:
 * labels not codes, filters and sort from the URL, bulk delete through a
 * confirmation with the server's refusals listed, row actions per right, and
 * inviting guardians in bulk only after a preview.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AccountList } from "@/components/portal/AccountList";
import * as api from "@/lib/portal";
import type { AccountListItem } from "@/lib/portal";
import * as school from "@/lib/school";
import { toast } from "@/lib/toast";

const PERMS = new Set<string>();
const mockSearchParams = new URLSearchParams();

jest.mock("@/lib/portal", () => ({
  ...jest.requireActual("@/lib/portal"),
  fetchAccounts: jest.fn(),
  bulkDeleteAccounts: jest.fn(),
  bulkInvite: jest.fn(),
  resendInvitation: jest.fn(),
  switchOff: jest.fn(),
  switchOn: jest.fn(),
}));
jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchGradeLevels: jest.fn(),
  fetchAcademicYears: jest.fn(),
  fetchClassOptions: jest.fn(),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({}),
  usePathname: () => "/school/portal/accounts",
  useSearchParams: () => mockSearchParams,
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "Africa/Accra" },
    formatDate: (iso: string) => `d:${iso}`,
    formatDateTime: (iso: string) => `dt:${iso}`,
  }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { is_admin: false, groups: [] } } }),
}));
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: PERMS.has("read"),
    canCreate: PERMS.has("create"),
    canUpdate: PERMS.has("update"),
    canDelete: PERMS.has("delete"),
    canSeePersonalData: false,
    has: (action: string) => PERMS.has(action),
  }),
}));

const fetchAccounts = api.fetchAccounts as jest.Mock;
const bulkDeleteAccounts = api.bulkDeleteAccounts as jest.Mock;
const bulkInvite = api.bulkInvite as jest.Mock;
const switchOff = api.switchOff as jest.Mock;

function account(overrides: Partial<AccountListItem>): AccountListItem {
  return {
    id: "u1",
    name: "Efua Mensah",
    email: "efua@example.com",
    kind: "guardian",
    state: "invited",
    invited_at: "2026-12-01T09:00:00Z",
    last_login: null,
    students: [{ id: "s1", name: "Ama Mensah" }],
    partner_id: "p1",
    student_id: null,
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  window.history.replaceState(null, "", "/");
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  PERMS.clear();
  ["read", "create", "update", "delete", "manage"].forEach((p) => PERMS.add(p));
  fetchAccounts.mockResolvedValue({
    items: [
      account({}),
      account({
        id: "u2",
        name: "Ama Mensah",
        email: "ama@example.com",
        kind: "student",
        state: "active",
        last_login: "2026-12-10T08:00:00Z",
        partner_id: null,
        student_id: "s1",
      }),
    ],
    total: 2,
    page: 1,
    size: 25,
    pages: 1,
  });
  (school.fetchGradeLevels as jest.Mock).mockResolvedValue([
    { id: "g1", name: "Basic 1", sequence: 1, is_active: true, class_count: 1 },
  ]);
  (school.fetchAcademicYears as jest.Mock).mockResolvedValue([{ id: "y1", name: "2026/27", is_current: true }]);
  (school.fetchClassOptions as jest.Mock).mockResolvedValue([]);
});

it("shows each account with labels, the children and a link to the student", async () => {
  render(<AccountList />);
  const row = (await screen.findByText("Efua Mensah")).closest("tr")!;
  expect(within(row).getByRole("link", { name: "Efua Mensah" })).toHaveAttribute("href", "/school/students/s1");
  expect(within(row).getByText("Guardian")).toBeInTheDocument();
  expect(within(row).getByText("Invited")).toBeInTheDocument();
  expect(within(row).getByText("Never")).toBeInTheDocument();
  expect(within(row).queryByText("guardian")).not.toBeInTheDocument();
  const student = screen.getAllByText("Ama Mensah").map((el) => el.closest("tr")!).find((tr) => within(tr).queryByText("Student"))!;
  expect(within(student).getByText("Active")).toBeInTheDocument();
  expect(within(student).getByText("dt:2026-12-10T08:00:00Z")).toBeInTheDocument();
});

it("sends the search, filters, sort and page from the URL", async () => {
  mockSearchParams.set("q", "mensah");
  mockSearchParams.set("kind", "student");
  mockSearchParams.set("state", "off");
  mockSearchParams.set("sort", "last_login");
  mockSearchParams.set("dir", "desc");
  mockSearchParams.set("page", "2");
  render(<AccountList />);
  await screen.findByText("Efua Mensah");
  expect(fetchAccounts).toHaveBeenCalledWith({
    q: "mensah",
    kind: "student",
    state: "off",
    sort: "-last_login",
    page: 2,
    size: 25,
  });
});

it("ignores a kind or state in the URL that is not a real choice", async () => {
  mockSearchParams.set("kind", "teacher");
  mockSearchParams.set("state", "expired");
  render(<AccountList />);
  await screen.findByText("Efua Mensah");
  expect(fetchAccounts).toHaveBeenCalledWith(expect.objectContaining({ kind: undefined, state: undefined }));
});

it("deletes the ticked accounts after confirming and lists what the server left alone", async () => {
  bulkDeleteAccounts.mockResolvedValue({ done: 1, skipped: ["staff@example.com is a staff sign-in and was left alone."] });
  render(<AccountList />);
  await screen.findByText("Efua Mensah");
  fireEvent.click(screen.getByLabelText("Select every account on this page"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("Delete 2 accounts?")).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Delete accounts" }));
  await waitFor(() => expect(bulkDeleteAccounts).toHaveBeenCalledWith(["u1", "u2"]));
  expect(await screen.findByText("staff@example.com is a staff sign-in and was left alone.")).toBeInTheDocument();
  expect(toast).toHaveBeenCalledWith("1 account deleted");
});

it("offers resend on an invitation and switch off on an account, each after confirming", async () => {
  switchOff.mockResolvedValue({ state: "off", message: "Account switched off.", user_id: "u2" });
  render(<AccountList />);
  const invited = (await screen.findByText("Efua Mensah")).closest("tr")!;
  expect(within(invited).getByRole("button", { name: "Resend" })).toBeInTheDocument();
  const active = screen.getByText("ama@example.com").closest("tr")!;
  expect(within(active).queryByRole("button", { name: "Resend" })).not.toBeInTheDocument();
  fireEvent.click(within(active).getByRole("button", { name: "Switch off" }));
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Switch off" }));
  await waitFor(() => expect(switchOff).toHaveBeenCalledWith("u2"));
  expect(toast).toHaveBeenCalledWith("Account switched off.");
});

it("hides what each right does not allow", async () => {
  PERMS.clear();
  PERMS.add("read");
  render(<AccountList />);
  await screen.findByText("Efua Mensah");
  expect(screen.queryByRole("button", { name: /Invite guardians/ })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Select every account on this page")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Resend" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Switch off" })).not.toBeInTheDocument();
});

it("counts the guardians first and invites them only when confirmed", async () => {
  bulkInvite
    .mockResolvedValueOnce({ invited: 3, already: 2, no_email: 1, problems: [] })
    .mockResolvedValueOnce({ invited: 3, already: 2, no_email: 1, problems: [] });
  render(<AccountList />);
  await screen.findByText("Efua Mensah");
  fireEvent.click(screen.getByRole("button", { name: /Invite guardians/ }));
  const dialog = screen.getByRole("dialog");

  // A list audience needs a pick, said before anything is sent.
  fireEvent.click(within(dialog).getByRole("radio", { name: "Grade levels" }));
  fireEvent.click(within(dialog).getByRole("button", { name: "Count guardians" }));
  expect(within(dialog).getByText("Choose at least one grade level.")).toBeInTheDocument();
  expect(bulkInvite).not.toHaveBeenCalled();

  fireEvent.click(await within(dialog).findByLabelText("Basic 1"));
  fireEvent.click(within(dialog).getByRole("button", { name: "Count guardians" }));
  await waitFor(() =>
    expect(bulkInvite).toHaveBeenCalledWith({
      audience: "grade_levels",
      grade_level_ids: ["g1"],
      class_ids: [],
      primary_only: true,
      dry_run: true,
    }),
  );
  expect(await within(dialog).findByText("3 guardians will be invited.")).toBeInTheDocument();
  expect(within(dialog).getByText(/2 guardians already have an account or sign in as staff/)).toBeInTheDocument();
  expect(within(dialog).getByText(/1 guardian has no email address/)).toBeInTheDocument();

  fireEvent.click(within(dialog).getByRole("button", { name: "Send 3 invitations" }));
  await waitFor(() => expect(bulkInvite).toHaveBeenLastCalledWith(expect.objectContaining({ dry_run: false })));
  expect(await screen.findByText("3 guardians invited.")).toBeInTheDocument();
  expect(toast).toHaveBeenCalledWith("3 invitations sent");
});
