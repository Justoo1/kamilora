/**
 * The Website overview (`/website`): an empty site shows zeros, the switch
 * is refused while the API lists a reason the site can't go on, switching
 * off asks first, and every tile links to its list with the right filter.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { WebsiteDashboard, visitsChange } from "@/components/website/dashboard/WebsiteDashboard";

let mockPermissions = ["read", "publish"];

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => `date:${iso}`,
    formatDateTime: (iso: string) => `time:${iso}`,
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "editor@test.com",
        full_name: "Site Editor",
        is_admin: false,
        groups: [{ app_name: "website", permissions: mockPermissions }],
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

const days = (counts: (n: number) => number) =>
  Array.from({ length: 30 }, (_, n) => ({
    day: `2026-03-${String(n + 1).padStart(2, "0")}`,
    views: counts(n),
  }));

const emptyDashboard = {
  exists: true,
  is_published: false,
  maintenance_mode: false,
  primary_url: "https://hill.example.org",
  pages: 0,
  published_pages: 0,
  unpublished_changes: 0,
  posts: 0,
  scheduled_posts: 0,
  upcoming_events: 0,
  new_submissions: 0,
  views: days(() => 0),
  views_30_days: 0,
  views_previous_30_days: 0,
  top_pages: [],
  recent_submissions: [],
  to_do: [],
};

const baseSite = {
  id: "site-1",
  name: "Hill School",
  is_published: false,
  primary_url: "https://hill.example.org",
  publish_problems: [] as string[],
  maintenance_mode: false,
};

let site = { ...baseSite };
let dashboard: typeof emptyDashboard | Record<string, unknown> = emptyDashboard;

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "publish"];
  site = { ...baseSite };
  dashboard = emptyDashboard;
  get.mockImplementation((path: string) => {
    if (path === "/website/site") return Promise.resolve({ exists: true, site, suggested_name: "Hill School", base_domain: null });
    if (path === "/website/dashboard") return Promise.resolve(dashboard);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

it("shows zeros for an empty site, never a dash", async () => {
  const { container } = render(<WebsiteDashboard />);
  await waitFor(() => expect(screen.getByRole("link", { name: /^Published pages: 0, of 0 pages/ })).toBeInTheDocument());

  expect(screen.getByRole("link", { name: /^Pages with unpublished changes: 0/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /^Published posts: 0/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "0 scheduled" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /^Upcoming events: 0/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /^New messages: 0/ })).toBeInTheDocument();

  expect(screen.getByTestId("visits-current")).toHaveTextContent(/^0$/);
  expect(screen.getByTestId("visits-previous")).toHaveTextContent(/^0$/);
  expect(screen.getByTestId("visits-change")).toHaveTextContent("0 (0%)");
  expect(screen.getByRole("img", { name: /0 visits in total/ })).toBeInTheDocument();
  expect(screen.getByText(/Nothing to do: 0 things/)).toBeInTheDocument();
  expect(screen.getByText(/No messages yet: 0 in the inbox/)).toBeInTheDocument();
  expect(screen.getByText(/0 visits\.$/)).toBeInTheDocument();

  expect(container.textContent).not.toMatch(/[—–]/);
  expect(screen.queryByLabelText("Loading")).not.toBeInTheDocument();
});

it("links each tile to its list with the right filter", async () => {
  dashboard = { ...emptyDashboard, pages: 6, published_pages: 4, unpublished_changes: 2, posts: 9, scheduled_posts: 3, upcoming_events: 5, new_submissions: 7 };
  render(<WebsiteDashboard />);
  const href = async (name: RegExp | string) => (await screen.findByRole("link", { name })).getAttribute("href");

  expect(await href(/^Published pages: 4, of 6 pages/)).toBe("/website/pages?status=published");
  expect(await href("All pages")).toBe("/website/pages");
  expect(await href(/^Pages with unpublished changes: 2/)).toBe("/website/pages?status=changed");
  expect(await href(/^Published posts: 9/)).toBe("/website/posts?status=published");
  expect(await href("3 scheduled")).toBe("/website/posts?status=scheduled");
  expect(await href(/^Upcoming events: 5/)).toBe("/website/events?when=upcoming");
  expect(await href(/^New messages: 7/)).toBe("/website/messages?status=new");
});

it("shows the site's address as a link and whether it is on", async () => {
  render(<WebsiteDashboard />);
  const link = await screen.findByRole("link", { name: "https://hill.example.org" });
  expect(link).toHaveAttribute("href", "https://hill.example.org");
  expect(screen.getByText("Switched off")).toBeInTheDocument();
  expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
});

it("disables the switch and lists the reasons while the site can't go on", async () => {
  site = { ...baseSite, publish_problems: ["Add a home page.", "Add an address for the site (Settings → Addresses)."] };
  render(<WebsiteDashboard />);
  const toggle = await screen.findByRole("switch");
  expect(toggle).toBeDisabled();
  expect(toggle).toHaveAttribute("title", expect.stringContaining("can't be switched on yet"));
  expect(screen.getByText("Add a home page.")).toBeInTheDocument();
  expect(screen.getByText("Add an address for the site (Settings → Addresses).")).toBeInTheDocument();
  fireEvent.click(toggle);
  expect(post).not.toHaveBeenCalled();
});

it("switches the site on when nothing stands in the way", async () => {
  post.mockResolvedValue({ ...baseSite, is_published: true });
  render(<WebsiteDashboard />);
  fireEvent.click(await screen.findByRole("switch"));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/website/site/publish", { is_published: true }));
});

it("shows the API's refusal when switching on fails", async () => {
  const { ApiError } = jest.requireActual("@/lib/api-client");
  post.mockRejectedValue(new ApiError("The site can't be switched on yet. Add a home page.", 409));
  render(<WebsiteDashboard />);
  fireEvent.click(await screen.findByRole("switch"));
  expect(await screen.findByText("The site can't be switched on yet. Add a home page.")).toBeInTheDocument();
});

it("asks before switching the site off", async () => {
  site = { ...baseSite, is_published: true };
  post.mockResolvedValue({ ...baseSite, is_published: false });
  render(<WebsiteDashboard />);
  const toggle = await screen.findByRole("switch");
  expect(toggle).toHaveAttribute("aria-checked", "true");
  fireEvent.click(toggle);
  expect(post).not.toHaveBeenCalled();
  expect(await screen.findByText("Switch the site off?")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Switch off" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/website/site/publish", { is_published: false }));
});

it("keeps the switch from someone who may not publish, and says why", async () => {
  mockPermissions = ["read"];
  render(<WebsiteDashboard />);
  expect(await screen.findByRole("switch")).toBeDisabled();
  expect(screen.getByText("Only someone who may publish can switch the site on or off.")).toBeInTheDocument();
});

it("says when maintenance mode is on", async () => {
  site = { ...baseSite, maintenance_mode: true };
  render(<WebsiteDashboard />);
  expect(await screen.findByText(/Maintenance mode is on/)).toBeInTheDocument();
});

it("draws a bar per day with its date and count, and the totals", async () => {
  dashboard = {
    ...emptyDashboard,
    views: days((n) => (n === 29 ? 12 : n === 0 ? 1 : 0)),
    views_30_days: 13,
    views_previous_30_days: 10,
    top_pages: [{ path: "/about", title: "About us", views: 8 }],
    to_do: ["Everything is ready: switch the site on."],
    recent_submissions: [
      {
        id: "sub-1",
        form: { id: "form-1", name: "Contact form" },
        submitter_name: "Ama Mensah",
        submitter_email: "ama@example.org",
        preview: "When do admissions open?",
        status: "new",
        spam_reason: null,
        created_at: "2026-03-30T10:00:00Z",
      },
    ],
  };
  const { container } = render(<WebsiteDashboard />);
  await waitFor(() => expect(screen.getByTestId("visits-current")).toHaveTextContent("13"));
  expect(screen.getByTestId("visits-change")).toHaveTextContent("+3 (+30%)");

  const titles = [...container.querySelectorAll("svg title")].map((t) => t.textContent);
  expect(titles).toHaveLength(30);
  expect(titles[0]).toBe("date:2026-03-01: 1 visit");
  expect(titles[29]).toBe("date:2026-03-30: 12 visits");

  expect(screen.getByText("About us")).toBeInTheDocument();
  expect(screen.getByText("Everything is ready: switch the site on.")).toBeInTheDocument();
  const message = screen.getByRole("link", { name: /Ama Mensah/ });
  expect(message).toHaveAttribute("href", "/website/messages/sub-1");
  expect(within(message).getByText("New")).toBeInTheDocument();
  expect(within(message).getByText(/time:2026-03-30T10:00:00Z/)).toBeInTheDocument();
});

it("words the change between the two periods", () => {
  expect(visitsChange(0, 0)).toBe("0 (0%)");
  expect(visitsChange(12, 0)).toBe("+12");
  expect(visitsChange(5, 10)).toBe("−5 (−50%)");
  expect(visitsChange(10, 10)).toBe("0 (0%)");
});
