/**
 * The pages list (`/website/pages`) against a mocked data layer: statuses
 * read as words, search, filter and sort go to the server, ticked pages are
 * deleted after a confirmation with what was refused listed, and a new page
 * opens in the editor.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { PageListContent, pageStatus } from "@/components/website/pages/PageListContent";
import * as api from "@/lib/website";
import type { PageListItem } from "@/lib/website";

const PERMS = new Set<string>();
const mockSearchParams = new URLSearchParams();
const push = jest.fn();
const mockToast = jest.fn();

jest.mock("@/lib/website", () => ({
  ...jest.requireActual("@/lib/website"),
  fetchSiteState: jest.fn(),
  listPages: jest.fn(),
  bulkDeletePages: jest.fn(),
  createPage: jest.fn(),
  fetchPageOptions: jest.fn(),
  fetchPageTemplates: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({}),
  usePathname: () => "/website/pages",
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
jest.mock("@/lib/toast", () => ({ toast: (...args: unknown[]) => mockToast(...args) }));

const listPages = api.listPages as jest.Mock;
const bulkDeletePages = api.bulkDeletePages as jest.Mock;
const createPage = api.createPage as jest.Mock;

function page(overrides: Partial<PageListItem>): PageListItem {
  return {
    id: "pg1",
    title: "Home",
    slug: "home",
    path: "/",
    is_home: true,
    status: "published",
    has_unpublished_changes: false,
    block_count: 4,
    published_at: "2026-03-01T09:00:00Z",
    updated_at: "2026-03-02T10:00:00Z",
    updated_by: { id: "u1", name: "Ama Owusu" },
    ...overrides,
  };
}

const lastParams = () => listPages.mock.calls[listPages.mock.calls.length - 1][0];

beforeEach(() => {
  jest.clearAllMocks();
  window.history.replaceState(null, "", "/");
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  PERMS.clear();
  ["read", "create", "update", "delete", "publish"].forEach((p) => PERMS.add(p));
  (api.fetchSiteState as jest.Mock).mockResolvedValue({ exists: true, site: { id: "s1", name: "Our school" }, suggested_name: "", base_domain: null });
  (api.fetchPageOptions as jest.Mock).mockResolvedValue([{ id: "pg1", title: "Home", path: "/", is_public: true }]);
  (api.fetchPageTemplates as jest.Mock).mockResolvedValue([
    { key: "blank", name: "Blank page", description: "" },
    { key: "about", name: "About", description: "Who you are and what you stand for" },
  ]);
  listPages.mockResolvedValue({
    items: [
      page({}),
      page({ id: "pg2", title: "Fees", slug: "fees", path: "/fees", is_home: false, has_unpublished_changes: true }),
      page({ id: "pg3", title: "Open day", slug: "open-day", path: "/open-day", is_home: false, status: "draft", published_at: null, updated_by: null }),
    ],
    total: 3,
    page: 1,
    size: 25,
    pages: 1,
  });
});

it("names each page's state in words", () => {
  expect(pageStatus({ status: "published", has_unpublished_changes: false })).toEqual({ label: "Published", tone: "good" });
  expect(pageStatus({ status: "published", has_unpublished_changes: true })).toEqual({ label: "Published, changes not yet public", tone: "warn" });
  expect(pageStatus({ status: "draft", has_unpublished_changes: true })).toEqual({ label: "Draft", tone: "neutral" });
});

it("lists pages with their address, status and who last changed them", async () => {
  render(<PageListContent />);
  const home = (await screen.findByText("Home")).closest("tr")!;
  expect(within(home).getByTitle("Home page")).toBeInTheDocument();
  expect(within(home).getByText("Published")).toBeInTheDocument();
  expect(within(home).getByText("dt:2026-03-01T09:00:00Z")).toBeInTheDocument();
  expect(within(home).getByText("Ama Owusu")).toBeInTheDocument();

  const fees = screen.getByText("Fees").closest("tr")!;
  expect(within(fees).getByText("/fees")).toBeInTheDocument();
  expect(within(fees).getByText("Published, changes not yet public")).toBeInTheDocument();

  const draft = screen.getByText("Open day").closest("tr")!;
  expect(within(draft).getByText("Draft")).toBeInTheDocument();
  expect(within(draft).getByText("Not published")).toBeInTheDocument();
  // Nothing was asked for that the user did not choose.
  expect(lastParams().sort).toBeUndefined();
});

it("sends the search, the status filter and the sorted column to the server", async () => {
  render(<PageListContent />);
  await screen.findByText("Fees");

  fireEvent.change(screen.getByLabelText("Search pages"), { target: { value: "50%" } });
  await waitFor(() => expect(lastParams().q).toBe("50%"));

  fireEvent.change(screen.getByLabelText("Status"), { target: { value: "changed" } });
  await waitFor(() => expect(lastParams().status).toBe("changed"));
  expect(lastParams().page).toBe(1);

  fireEvent.click(screen.getByRole("button", { name: /Title/ }));
  await waitFor(() => expect(lastParams().sort).toBe("title"));
  fireEvent.click(screen.getByRole("button", { name: /Title/ }));
  await waitFor(() => expect(lastParams().sort).toBe("-title"));
});

it("deletes ticked pages after a confirmation and lists what was refused", async () => {
  bulkDeletePages.mockResolvedValue({
    deleted: 1,
    failed: [{ id: "pg1", label: "Home", reason: "This is the home page. Make another page the home page first." }],
  });
  render(<PageListContent />);
  await screen.findByText("Fees");
  expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument();

  fireEvent.click(screen.getByLabelText("Select Home"));
  fireEvent.click(screen.getByLabelText("Select Fees"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  expect(bulkDeletePages).not.toHaveBeenCalled();

  const dialog = screen.getByRole("dialog", { name: "Delete 2 pages?" });
  fireEvent.click(within(dialog).getByRole("button", { name: /^Delete/ }));
  await waitFor(() => expect(bulkDeletePages).toHaveBeenCalledWith(["pg1", "pg2"]));
  expect(await screen.findByText("1 page was not deleted:")).toBeInTheDocument();
  expect(screen.getByText("Home: This is the home page. Make another page the home page first.")).toBeInTheDocument();
  expect(mockToast).toHaveBeenCalledWith("1 page deleted");
});

it("offers no ticking, deleting or new page to someone who can only read", async () => {
  PERMS.clear();
  PERMS.add("read");
  render(<PageListContent />);
  await screen.findByText("Fees");
  expect(screen.queryByLabelText("Select Fees")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /New page/ })).not.toBeInTheDocument();
});

it("refuses a new page with no title or a bad address, then opens the new page in the editor", async () => {
  createPage.mockResolvedValue({ id: "pg9" });
  render(<PageListContent />);
  await screen.findByText("Fees");
  fireEvent.click(screen.getByRole("button", { name: /New page/ }));
  const dialog = screen.getByRole("dialog", { name: "New page" });

  fireEvent.change(within(dialog).getByLabelText(/^Address/), { target: { value: "Bad Address!" } });
  fireEvent.click(within(dialog).getByRole("button", { name: /Create/ }));
  expect(within(dialog).getByText("Title is required.")).toBeInTheDocument();
  expect(within(dialog).getByText("Address can only have lowercase letters, digits and hyphens.")).toBeInTheDocument();
  expect(createPage).not.toHaveBeenCalled();

  fireEvent.change(within(dialog).getByLabelText(/^Title/), { target: { value: "  Term dates " } });
  expect(within(dialog).queryByText("Title is required.")).not.toBeInTheDocument();
  fireEvent.change(within(dialog).getByLabelText(/^Address/), { target: { value: "term-dates" } });
  fireEvent.click(within(dialog).getByRole("button", { name: /Create/ }));

  await waitFor(() => expect(push).toHaveBeenCalledWith("/website/pages/pg9"));
  expect(createPage).toHaveBeenCalledWith({ title: "Term dates", slug: "term-dates", template: "blank", copy_of: null });
  expect(mockToast).toHaveBeenCalledWith("Page created");
});
