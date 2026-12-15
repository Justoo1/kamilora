/**
 * Website → Settings → Addresses: the list, adding an address (validated as
 * the server does), and the check / make primary / remove actions.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { DomainList, domainProblem } from "@/components/website/settings/DomainList";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website/settings/domains"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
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
        groups: [{ app_name: "website", permissions: ["read", "create", "update", "delete", "configure"] }],
      },
      accessToken: "token",
    },
  }),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    put: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
  },
}));

import { ApiError, apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;
const del = apiClient.delete as jest.Mock;

const free = {
  id: "d-1",
  hostname: "stmarys.sites.example.com",
  kind: "subdomain",
  is_primary: true,
  verified_at: "2026-03-01T09:00:00Z",
  last_checked_at: "2026-03-01T09:00:00Z",
  last_check_error: null,
  url: "https://stmarys.sites.example.com",
};
const own = {
  id: "d-2",
  hostname: "www.stmarys.example.org",
  kind: "custom",
  is_primary: false,
  verified_at: null,
  last_checked_at: "2026-03-02T10:00:00Z",
  last_check_error: "Nothing answered at this address. Check that its DNS record points at this service.",
  url: "https://www.stmarys.example.org",
};
const fresh = { ...own, id: "d-3", hostname: "another.example.org", url: "https://another.example.org", last_checked_at: null, last_check_error: null };

let baseDomain: string | null;
let domains: (typeof free)[];

const row = (hostname: string) => screen.getByText(hostname).closest("tr") as HTMLElement;
const hostnames = () =>
  within(screen.getByRole("table")).getAllByRole("link").map((a) => a.textContent);

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  baseDomain = "sites.example.com";
  domains = [free, own, fresh] as (typeof free)[];
  get.mockImplementation((path: string) => {
    if (path === "/website/site") {
      return Promise.resolve({ exists: true, site: { id: "site-1", name: "St Mary's" }, suggested_name: "St Mary's", base_domain: baseDomain });
    }
    if (path === "/website/domains") return Promise.resolve(domains);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

async function open() {
  render(<DomainList />);
  await screen.findByText(free.hostname);
}

async function openDialog() {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Add an address" }));
  return screen.getByRole("dialog");
}

describe("the list", () => {
  it("shows each address as a link, with its kind, primary mark and last check", async () => {
    await open();
    expect(screen.getByRole("link", { name: free.hostname })).toHaveAttribute("href", free.url);
    expect(within(row(free.hostname)).getByText("Free address")).toBeInTheDocument();
    expect(within(row(free.hostname)).getByText("Primary")).toBeInTheDocument();
    expect(within(row(free.hostname)).getByText("Working")).toBeInTheDocument();
    expect(within(row(free.hostname)).getByText("Checked at:2026-03-01T09:00:00Z")).toBeInTheDocument();

    expect(within(row(own.hostname)).getByText("Own domain")).toBeInTheDocument();
    expect(within(row(own.hostname)).getByText(own.last_check_error)).toBeInTheDocument();
    expect(within(row(fresh.hostname)).getByText("Not checked yet")).toBeInTheDocument();
    expect(screen.getByText("3 addresses")).toBeInTheDocument();
  });

  it("sorts by a heading in the browser and keeps it in the URL", async () => {
    await open();
    expect(hostnames()).toEqual([free.hostname, own.hostname, fresh.hostname]);
    fireEvent.click(screen.getByRole("button", { name: /^Address/ }));
    await waitFor(() => expect(hostnames()).toEqual([fresh.hostname, free.hostname, own.hostname]));
    expect(window.location.search).toContain("sort=hostname");
    fireEvent.click(screen.getByRole("button", { name: /^Address/ }));
    await waitFor(() => expect(hostnames()).toEqual([own.hostname, free.hostname, fresh.hostname]));
    // One request: the list is sorted here, not asked for again.
    expect(get.mock.calls.filter(([path]) => path === "/website/domains")).toHaveLength(1);
  });

  it("filters by the search box", async () => {
    await open();
    fireEvent.change(screen.getByLabelText("Search addresses"), { target: { value: "ANOTHER" } });
    await waitFor(() => expect(hostnames()).toEqual([fresh.hostname]));
    expect(screen.getByText("1 of 3 addresses match")).toBeInTheDocument();
    expect(window.location.search).toContain("q=ANOTHER");
  });

  it("says so when there are none", async () => {
    domains = [];
    render(<DomainList />);
    expect(await screen.findByText(/No addresses yet/)).toBeInTheDocument();
    expect(screen.getByText("0 addresses")).toBeInTheDocument();
  });
});

describe("the rules for an address", () => {
  it("reads a free name as the server does", () => {
    expect(domainProblem("subdomain", "", "x.test")).toBe("Name is required.");
    expect(domainProblem("subdomain", "St-Marys", "x.test")).toBeNull();
    for (const bad of ["-stmarys", "stmarys-", "st marys", "st.marys", "st_marys", "a".repeat(64)]) {
      expect(domainProblem("subdomain", bad, "x.test")).toMatch(/^Name can only have letters, digits and hyphens/);
    }
  });

  it("reads an own domain as the server does", () => {
    expect(domainProblem("custom", " ", null)).toBe("Domain is required.");
    for (const good of ["www.example.org", "https://WWW.Example.org/contact", "example.org."]) {
      expect(domainProblem("custom", good, null)).toBeNull();
    }
    for (const bad of ["example", "exa mple.org", "-a.org", "192.168.0.1", "a..org"]) {
      expect(domainProblem("custom", bad, null)).toBe("Domain must look like www.example.org.");
    }
    expect(domainProblem("custom", "me.x.test", "x.test")).toBe(
      "Addresses under x.test are free addresses: add one as a free address instead.",
    );
  });
});

describe("adding an address", () => {
  it("refuses a blank or badly shaped free name inside the dialog", async () => {
    const dialog = await openDialog();
    expect(within(dialog).getByText(".sites.example.com")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Add address" }));
    expect(within(dialog).getByText("Name is required.")).toBeInTheDocument();

    fireEvent.change(within(dialog).getByLabelText(/^Name/), { target: { value: "-stmarys" } });
    expect(within(dialog).queryByText("Name is required.")).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Add address" }));
    expect(within(dialog).getByText(/Name can only have letters, digits and hyphens/)).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it("adds a free address", async () => {
    post.mockResolvedValue({ ...free, id: "d-9" });
    const dialog = await openDialog();
    fireEvent.change(within(dialog).getByLabelText(/^Name/), { target: { value: " StMarys " } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add address" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/website/domains", { kind: "subdomain", value: "stmarys" }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    // The list is asked for again.
    await waitFor(() =>
      expect(get.mock.calls.filter(([path]) => path === "/website/domains").length).toBeGreaterThan(1),
    );
  });

  it("adds an own domain without its scheme or path, and shows the setup steps", async () => {
    post.mockResolvedValue({ ...own, id: "d-9" });
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("radio", { name: /Own domain/ }));
    expect(within(dialog).getByText(/Point the domain at this installation, as your administrator instructs/)).toBeInTheDocument();
    expect(within(dialog).getByText(/The check passes once the domain reaches this site/)).toBeInTheDocument();

    fireEvent.change(within(dialog).getByLabelText(/^Domain/), { target: { value: "example" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add address" }));
    expect(within(dialog).getByText("Domain must look like www.example.org.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText(/^Domain/), { target: { value: "https://WWW.StMarys.example.org/home" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add address" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/website/domains", { kind: "custom", value: "www.stmarys.example.org" }),
    );
  });

  it("shows the server's refusal under the field, inside the dialog", async () => {
    post.mockRejectedValue(
      new ApiError("'admin' is reserved. Choose another name.", 422, null, {
        fields: { value: "'admin' is reserved. Choose another name." },
      }),
    );
    const dialog = await openDialog();
    fireEvent.change(within(dialog).getByLabelText(/^Name/), { target: { value: "admin" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add address" }));
    expect(await within(dialog).findByText("'admin' is reserved. Choose another name.")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("offers only an own domain when the installation has no free addresses", async () => {
    baseDomain = null;
    const dialog = await openDialog();
    expect(within(dialog).getByRole("radio", { name: /Free address/ })).toBeDisabled();
    expect(within(dialog).getByText(/Free addresses are not set up on this installation/)).toBeInTheDocument();
    expect(within(dialog).getByRole("radio", { name: /Own domain/ })).toBeChecked();
    expect(within(dialog).getByLabelText(/^Domain/)).toBeInTheDocument();
  });

  it("starts empty each time it opens", async () => {
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("button", { name: "Add address" }));
    expect(within(dialog).getByText("Name is required.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add an address" }));
    expect(screen.queryByText("Name is required.")).not.toBeInTheDocument();
  });
});

describe("actions on an address", () => {
  it("checks an address and asks for the list again", async () => {
    post.mockResolvedValue({ ...own, last_check_error: null, verified_at: "2026-03-03T00:00:00Z" });
    await open();
    fireEvent.click(within(row(own.hostname)).getByRole("button", { name: "Check now" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/website/domains/d-2/check", {}));
    await waitFor(() =>
      expect(get.mock.calls.filter(([path]) => path === "/website/domains").length).toBeGreaterThan(1),
    );
  });

  it("makes an address the primary one; the primary one can't be chosen again", async () => {
    post.mockResolvedValue([]);
    await open();
    const primaryButton = within(row(free.hostname)).getByRole("button", { name: "Make primary" });
    expect(primaryButton).toBeDisabled();
    expect(primaryButton).toHaveAttribute("title", "This is already the primary address");

    fireEvent.click(within(row(own.hostname)).getByRole("button", { name: "Make primary" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/website/domains/d-2/primary", {}));
  });

  it("removes an address after confirming", async () => {
    del.mockResolvedValue(undefined);
    await open();
    fireEvent.click(within(row(own.hostname)).getByRole("button", { name: "Remove" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(`Remove ${own.hostname}?`)).toBeInTheDocument();
    expect(del).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(del).toHaveBeenCalledWith("/website/domains/d-2"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows why the server refused to remove an address", async () => {
    const refusal =
      "This is the site's only address and the site is switched on. Add another address or switch the site off first.";
    del.mockRejectedValue(new ApiError(refusal, 409));
    await open();
    fireEvent.click(within(row(free.hostname)).getByRole("button", { name: "Remove" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText(refusal)).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
