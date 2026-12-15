/**
 * Website → Settings → Redirects: the list's request (search, sort, page from
 * the URL), adding and changing a redirect with the server's rules, and bulk
 * delete.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { RedirectList, redirectProblems } from "@/components/website/settings/RedirectList";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website/settings/redirects"),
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
const put = apiClient.put as jest.Mock;
const del = apiClient.delete as jest.Mock;

const manual = {
  id: "r-1",
  from_path: "/admissions-2024",
  to_path: "/admissions",
  is_automatic: false,
  created_at: "2026-02-01T08:00:00Z",
};
const automatic = {
  id: "r-2",
  from_path: "/about-us",
  to_path: "/about",
  is_automatic: true,
  created_at: "2026-02-03T08:00:00Z",
};

const listCalls = () =>
  get.mock.calls.map(([path]) => path as string).filter((p) => p.startsWith("/website/redirects"));
const row = (path: string) => screen.getByText(path).closest("tr") as HTMLElement;

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  get.mockImplementation((path: string) => {
    if (path === "/website/site") {
      return Promise.resolve({ exists: true, site: { id: "site-1", name: "St Mary's" }, suggested_name: "St Mary's", base_domain: null });
    }
    if (path.startsWith("/website/redirects")) {
      return Promise.resolve({ items: [manual, automatic], total: 2, page: 1, size: 25, pages: 1 });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

async function open() {
  render(<RedirectList />);
  await screen.findByText(manual.from_path);
}

async function openDialog(button: string | RegExp = "Add a redirect") {
  await open();
  fireEvent.click(screen.getByRole("button", { name: button }));
  return screen.getByRole("dialog");
}

const fill = (dialog: HTMLElement, from: string, to: string) => {
  fireEvent.change(within(dialog).getByLabelText(/^Old address/), { target: { value: from } });
  fireEvent.change(within(dialog).getByLabelText(/^New address/), { target: { value: to } });
};
const saveIn = (dialog: HTMLElement) => fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));

describe("the list", () => {
  it("asks for the first page with no sort when nothing is chosen", async () => {
    await open();
    const url = new URL(listCalls()[0], "http://x");
    expect(url.pathname).toBe("/website/redirects");
    expect(Object.fromEntries(url.searchParams)).toEqual({ page: "1", size: "25" });
  });

  it("sends the search, sort and page from the URL", async () => {
    mockSearchParams.set("q", "admissions");
    mockSearchParams.set("sort", "created_at");
    mockSearchParams.set("dir", "desc");
    mockSearchParams.set("page", "2");
    await open();
    expect(Object.fromEntries(new URL(listCalls()[0], "http://x").searchParams)).toEqual({
      q: "admissions",
      sort: "-created_at",
      page: "2",
      size: "25",
    });
  });

  it("sorts by each heading on the server: ascending, then descending", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: /^Old address/ }));
    await waitFor(() => expect(listCalls().at(-1)).toContain("sort=from_path"));
    expect(window.location.search).toContain("sort=from_path");
    fireEvent.click(screen.getByRole("button", { name: /^Old address/ }));
    await waitFor(() => expect(listCalls().at(-1)).toContain("sort=-from_path"));

    fireEvent.click(screen.getByRole("button", { name: /^New address/ }));
    await waitFor(() => expect(listCalls().at(-1)).toContain("sort=to_path"));
    fireEvent.click(screen.getByRole("button", { name: /^Added by/ }));
    await waitFor(() => expect(listCalls().at(-1)).toContain("sort=is_automatic"));
    fireEvent.click(screen.getByRole("button", { name: /^Added\s*,/ }));
    await waitFor(() => expect(listCalls().at(-1)).toContain("sort=created_at"));
  });

  it("puts the search into the request and the URL, back on page 1", async () => {
    mockSearchParams.set("page", "3");
    await open();
    fireEvent.change(screen.getByLabelText("Search redirects"), { target: { value: "100%" } });
    await waitFor(() => expect(listCalls().at(-1)).toContain("q=100%25"));
    expect(listCalls().at(-1)).toContain("page=1");
    expect(window.location.search).toContain("q=100%25");
  });

  it("labels automatic redirects and shows dates in the company's format", async () => {
    await open();
    expect(within(row(automatic.from_path)).getByText("Automatic")).toBeInTheDocument();
    expect(within(row(manual.from_path)).getByText("By hand")).toBeInTheDocument();
    expect(within(row(manual.from_path)).getByText("date:2026-02-01T08:00:00Z")).toBeInTheDocument();
  });
});

describe("the rules for a redirect", () => {
  it("names every problem", () => {
    expect(redirectProblems(" ", "")).toEqual({
      from_path: "Old address is required.",
      to_path: "New address is required.",
    });
    expect(redirectProblems("old", "new")).toEqual({
      from_path: "Old address must start with / and have no spaces.",
      to_path: expect.stringMatching(/^New address must start with \/ and have no spaces/),
    });
    expect(redirectProblems("//evil.example", "/ok").from_path).toBeDefined();
    expect(redirectProblems("/a b", "/ok").from_path).toBeDefined();
    expect(redirectProblems("/old", "ftp://example.org").to_path).toBeDefined();
  });

  it("accepts a path or a full address", () => {
    expect(redirectProblems("/old", "/new")).toEqual({});
    expect(redirectProblems("/old", "https://example.org/new")).toEqual({});
    expect(redirectProblems("/old", "http://example.org")).toEqual({});
  });

  it("refuses the same address twice, read the way the server stores it", () => {
    const same = { to_path: "New address must differ from the old address." };
    expect(redirectProblems("/old", "/old")).toEqual(same);
    expect(redirectProblems("/Old/", "/old")).toEqual(same);
    expect(redirectProblems("/old?x=1", "/old#top")).toEqual(same);
  });
});

describe("adding and changing", () => {
  it("shows every problem at once, inside the dialog", async () => {
    const dialog = await openDialog();
    saveIn(dialog);
    expect(within(dialog).getByText("Old address is required.")).toBeInTheDocument();
    expect(within(dialog).getByText("New address is required.")).toBeInTheDocument();

    fill(dialog, "old-page", "/new-page");
    expect(within(dialog).queryByText("Old address is required.")).not.toBeInTheDocument();
    saveIn(dialog);
    expect(within(dialog).getByText("Old address must start with / and have no spaces.")).toBeInTheDocument();

    fill(dialog, "/same", "/same/");
    saveIn(dialog);
    expect(within(dialog).getByText("New address must differ from the old address.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it("adds a redirect, trimmed", async () => {
    post.mockResolvedValue({ ...manual, id: "r-9" });
    const dialog = await openDialog();
    fill(dialog, " /old-page ", " https://example.org/new ");
    saveIn(dialog);
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/website/redirects", {
        from_path: "/old-page",
        to_path: "https://example.org/new",
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(listCalls().length).toBeGreaterThan(1));
  });

  it("shows the server's duplicate and loop messages under the right field", async () => {
    post.mockRejectedValueOnce(
      new ApiError("/old already redirects to /x.", 422, null, { fields: { from_path: "/old already redirects to /x." } }),
    );
    const dialog = await openDialog();
    fill(dialog, "/old", "/new");
    saveIn(dialog);
    const duplicate = await within(dialog).findByText("/old already redirects to /x.");
    expect(duplicate.closest("div")).toContainElement(within(dialog).getByLabelText(/^Old address/));

    const loop = "/new already redirects to /old2, so the two would send visitors round in a circle.";
    post.mockRejectedValueOnce(new ApiError(loop, 422, null, { fields: { to_path: loop } }));
    fill(dialog, "/old2", "/new");
    expect(within(dialog).queryByText("/old already redirects to /x.")).not.toBeInTheDocument();
    saveIn(dialog);
    const message = await within(dialog).findByText(loop);
    expect(message.closest("div")).toContainElement(within(dialog).getByLabelText(/^New address/));
  });

  it("changes a redirect; Save waits for a change", async () => {
    put.mockResolvedValue({ ...manual, to_path: "/apply" });
    const dialog = await openDialog(`Change the redirect from ${manual.from_path}`);
    expect(within(dialog).getByLabelText(/^Old address/)).toHaveValue(manual.from_path);
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();

    fireEvent.change(within(dialog).getByLabelText(/^New address/), { target: { value: "/apply" } });
    saveIn(dialog);
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/website/redirects/r-1", { from_path: manual.from_path, to_path: "/apply" }),
    );
  });

  it("says an automatic redirect stops being automatic once changed", async () => {
    const dialog = await openDialog(`Change the redirect from ${automatic.from_path}`);
    expect(within(dialog).getByText(/no longer\s+marked automatic/)).toBeInTheDocument();
  });

  it("starts empty each time it opens", async () => {
    const dialog = await openDialog();
    saveIn(dialog);
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add a redirect" }));
    expect(screen.queryByText("Old address is required.")).not.toBeInTheDocument();
    expect(screen.getByLabelText(/^Old address/)).toHaveValue("");
  });
});

describe("deleting", () => {
  it("deletes one after confirming", async () => {
    del.mockResolvedValue(undefined);
    await open();
    fireEvent.click(screen.getByRole("button", { name: `Delete the redirect from ${manual.from_path}` }));
    expect(del).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(del).toHaveBeenCalledWith("/website/redirects/r-1"));
  });

  it("deletes the selected redirects together", async () => {
    post.mockResolvedValue({ deleted: 2, failed: [] });
    await open();
    expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Select every redirect on this page"));
    fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
    expect(screen.getByText("Delete 2 redirects?")).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/website/redirects/bulk-delete", { ids: ["r-1", "r-2"] }),
    );
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument());
  });

  it("lists what a bulk delete refused, with the reason", async () => {
    post.mockResolvedValue({ deleted: 0, failed: [{ id: "r-1", label: "/admissions-2024", reason: "Not allowed." }] });
    await open();
    fireEvent.click(screen.getByLabelText(`Select the redirect from ${manual.from_path}`));
    fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("1 could not be deleted:")).toBeInTheDocument();
    expect(screen.getByText("/admissions-2024: Not allowed.")).toBeInTheDocument();
  });
});
