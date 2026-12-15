/**
 * The forms list (`/website/forms`): search, the active filter and the sorted
 * column go to the server, and a bulk delete shows why a form was kept.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { FormList } from "@/components/website/forms/FormList";

const mockSearchParams = new URLSearchParams();
const mockPush = jest.fn();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website/forms"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
  useParams: jest.fn(() => ({})),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => `date:${iso}`,
    formatDateTime: (iso: string) => `at:${iso}`,
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "web@test.com",
        full_name: "Web Manager",
        is_admin: false,
        groups: [{ app_name: "website", permissions: ["read", "create", "update", "delete"] }],
      },
      accessToken: "token",
    },
  }),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), post: jest.fn(), put: jest.fn(), patch: jest.fn(), delete: jest.fn() },
}));

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;

const contact = {
  id: "form-1",
  name: "Contact us",
  is_active: true,
  field_count: 4,
  submission_count: 12,
  new_count: 3,
  used_on: ["Contact", "Home"],
  updated_at: "2026-03-01T10:00:00Z",
};
const visit = {
  id: "form-2",
  name: "Book a visit",
  is_active: false,
  field_count: 2,
  submission_count: 0,
  new_count: 0,
  used_on: [],
  updated_at: "2026-02-01T10:00:00Z",
};

const listCalls = () =>
  get.mock.calls.map(([path]) => path as string).filter((p) => p.startsWith("/website/forms"));
const lastQuery = () => Object.fromEntries(new URL(listCalls().at(-1)!, "http://x").searchParams);

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  get.mockImplementation((path: string) => {
    if (path === "/website/site") return Promise.resolve({ exists: true, site: { id: "site-1", name: "Site" } });
    if (path.startsWith("/website/forms")) {
      return Promise.resolve({ items: [contact, visit], total: 2, page: 1, size: 25, pages: 1 });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

it("shows each form with words, not codes, and where it is used", async () => {
  render(<FormList />);
  const row = (await screen.findByText("Contact us")).closest("tr")!;
  expect(within(row).getByText("4")).toBeInTheDocument();
  expect(within(row).getByText("12")).toBeInTheDocument();
  expect(within(row).getByText("3 new")).toBeInTheDocument();
  expect(within(row).getByText("Contact, Home")).toBeInTheDocument();
  expect(within(row).getByText("Active")).toBeInTheDocument();
  expect(within(row).getByText("at:2026-03-01T10:00:00Z")).toBeInTheDocument();

  const other = screen.getByText("Book a visit").closest("tr")!;
  expect(within(other).getByText("Switched off")).toBeInTheDocument();
  expect(within(other).getByText("Not on a page")).toBeInTheDocument();
  expect(screen.queryByText("true")).not.toBeInTheDocument();
});

it("asks for the plain list when nothing is chosen", async () => {
  render(<FormList />);
  await screen.findByText("Contact us");
  expect(lastQuery()).toEqual({ page: "1", size: "25" });
});

it("sends search, the active filter and the sort from the URL", async () => {
  mockSearchParams.set("q", "contact");
  mockSearchParams.set("active", "no");
  mockSearchParams.set("sort", "updated_at");
  mockSearchParams.set("dir", "desc");
  render(<FormList />);
  await screen.findByText("Contact us");
  expect(lastQuery()).toEqual({ q: "contact", active: "false", sort: "-updated_at", page: "1", size: "25" });
});

it("sorts by a heading, ascending first and then descending", async () => {
  render(<FormList />);
  await screen.findByText("Contact us");
  fireEvent.click(screen.getByRole("button", { name: /Name/ }));
  await waitFor(() => expect(lastQuery().sort).toBe("name"));
  fireEvent.click(screen.getByRole("button", { name: /Name/ }));
  await waitFor(() => expect(lastQuery().sort).toBe("-name"));
  // Counts are not sortable on the server: plain headings.
  expect(screen.queryByRole("button", { name: /Questions/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Messages/ })).not.toBeInTheDocument();
});

it("filters by active from the dropdown and searches as typed", async () => {
  render(<FormList />);
  await screen.findByText("Contact us");
  fireEvent.change(screen.getByLabelText("Active or switched off"), { target: { value: "yes" } });
  await waitFor(() => expect(lastQuery().active).toBe("true"));
  fireEvent.change(screen.getByLabelText("Search forms"), { target: { value: "100%" } });
  await waitFor(() => expect(lastQuery().q).toBe("100%"));
});

it("deletes the ticked forms after asking, and says why one was kept", async () => {
  post.mockResolvedValue({
    deleted: 1,
    failed: [{ id: "form-1", label: "Contact us", reason: "This form is on the page 'Contact'. Take it off the page first." }],
  });
  render(<FormList />);
  await screen.findByText("Contact us");
  expect(screen.queryByRole("button", { name: /^Delete/ })).not.toBeInTheDocument();

  fireEvent.click(screen.getByLabelText("Select Contact us"));
  fireEvent.click(screen.getByLabelText("Select Book a visit"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  expect(post).not.toHaveBeenCalled();
  expect(screen.getByText("Delete 2 forms?")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));

  await waitFor(() =>
    expect(post).toHaveBeenCalledWith("/website/forms/bulk-delete", { ids: ["form-1", "form-2"] }),
  );
  expect(await screen.findByText(/1 form deleted\. 1 could not be deleted:/)).toBeInTheDocument();
  expect(screen.getByText(/This form is on the page 'Contact'/)).toBeInTheDocument();
  // The one that was kept stays ticked.
  expect(screen.getByRole("button", { name: "Delete (1)" })).toBeInTheDocument();
});

it("opens the builder for a new form", async () => {
  render(<FormList />);
  await screen.findByText("Contact us");
  fireEvent.click(screen.getByRole("button", { name: /New form/ }));
  expect(mockPush).toHaveBeenCalledWith("/website/forms/new");
});
