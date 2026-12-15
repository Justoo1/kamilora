/**
 * The news list (`/website/posts`) against a mocked data layer: rows show
 * labels, not codes; search, filters and the sorted column go to the server
 * and into the URL; ticked rows are deleted after a confirmation, and what
 * could not be deleted is listed with the reason.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { PostListContent } from "@/components/website/posts/PostListContent";
import * as api from "@/lib/website";
import type { PostListItem } from "@/lib/website";

const PERMS = new Set<string>();
const mockSearchParams = new URLSearchParams();
const push = jest.fn();

jest.mock("@/lib/website", () => ({
  ...jest.requireActual("@/lib/website"),
  fetchSiteState: jest.fn(),
  listPosts: jest.fn(),
  bulkDeletePosts: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({}),
  usePathname: () => "/website/posts",
  useSearchParams: () => mockSearchParams,
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "Africa/Nairobi" },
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

const listPosts = api.listPosts as jest.Mock;
const bulkDeletePosts = api.bulkDeletePosts as jest.Mock;

function post(overrides: Partial<PostListItem>): PostListItem {
  return {
    id: "p1",
    title: "Sports day results",
    slug: "sports-day-results",
    path: "/news/sports-day-results",
    kind: "news",
    excerpt: null,
    is_pinned: false,
    status: "published",
    publish_at: null,
    published_at: "2026-03-01T09:00:00Z",
    author: { id: "u1", name: "Ama Owusu" },
    cover: null,
    updated_at: "2026-03-02T10:00:00Z",
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  window.history.replaceState(null, "", "/");
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  PERMS.clear();
  ["read", "create", "update", "delete", "publish"].forEach((p) => PERMS.add(p));
  (api.fetchSiteState as jest.Mock).mockResolvedValue({
    exists: true,
    site: { id: "s1", name: "Our school" },
    suggested_name: "",
    base_domain: null,
  });
  listPosts.mockResolvedValue({
    items: [
      post({}),
      post({
        id: "p2",
        title: "School closed on Friday",
        slug: "closed-friday",
        path: "/news/closed-friday",
        kind: "announcement",
        status: "scheduled",
        is_pinned: true,
        published_at: null,
        publish_at: "2026-04-01T06:00:00Z",
        author: null,
      }),
    ],
    total: 2,
    page: 1,
    size: 25,
    pages: 1,
  });
});

it("shows each post with labels, its author, and when it goes out", async () => {
  render(<PostListContent />);
  const row = (await screen.findByText("School closed on Friday")).closest("tr")!;
  expect(within(row).getByText("Announcement")).toBeInTheDocument();
  expect(within(row).getByText("Scheduled")).toBeInTheDocument();
  expect(within(row).getByText("Pinned")).toBeInTheDocument();
  expect(within(row).getByText("dt:2026-04-01T06:00:00Z")).toBeInTheDocument();
  expect(within(row).getByText("Not yet")).toBeInTheDocument();
  // Labels, never the stored codes (CB-17).
  expect(within(row).queryByText("announcement")).not.toBeInTheDocument();
  expect(within(row).queryByText("scheduled")).not.toBeInTheDocument();

  const first = screen.getByText("Sports day results").closest("tr")!;
  expect(within(first).getByText("News")).toBeInTheDocument();
  expect(within(first).getByText("Published")).toBeInTheDocument();
  expect(within(first).getByText("Ama Owusu")).toBeInTheDocument();
  expect(within(first).getByText("dt:2026-03-01T09:00:00Z")).toBeInTheDocument();
  expect(within(first).queryByText("Pinned")).not.toBeInTheDocument();
});

it("sends the search, filters and sort from the URL with the request", async () => {
  mockSearchParams.set("q", "sports");
  mockSearchParams.set("status", "published");
  mockSearchParams.set("kind", "news");
  mockSearchParams.set("sort", "updated_at");
  mockSearchParams.set("dir", "desc");
  mockSearchParams.set("page", "2");
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  expect(listPosts).toHaveBeenCalledWith({
    q: "sports",
    status: "published",
    kind: "news",
    sort: "-updated_at",
    page: 2,
    size: 25,
  });
});

it("ignores a filter value in the URL that is not a real choice", async () => {
  mockSearchParams.set("status", "deleted");
  mockSearchParams.set("kind", "blog");
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  expect(listPosts).toHaveBeenCalledWith(
    expect.objectContaining({ status: undefined, kind: undefined, sort: undefined }),
  );
});

it("puts the search and the filters into the request and the URL", async () => {
  render(<PostListContent />);
  await screen.findByText("Sports day results");

  fireEvent.change(screen.getByLabelText("Search posts"), { target: { value: "closed" } });
  await waitFor(() => expect(listPosts).toHaveBeenLastCalledWith(expect.objectContaining({ q: "closed", page: 1 })));
  expect(window.location.search).toContain("q=closed");

  fireEvent.change(screen.getByLabelText("Status"), { target: { value: "draft" } });
  await waitFor(() => expect(listPosts).toHaveBeenLastCalledWith(expect.objectContaining({ status: "draft" })));
  expect(window.location.search).toContain("status=draft");

  fireEvent.change(screen.getByLabelText("Type"), { target: { value: "announcement" } });
  await waitFor(() =>
    expect(listPosts).toHaveBeenLastCalledWith(expect.objectContaining({ kind: "announcement", status: "draft" })),
  );
});

it("offers the filter choices by their labels", async () => {
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  const labels = (name: string) =>
    within(screen.getByLabelText(name)).getAllByRole("option").map((o) => o.textContent);
  expect(labels("Status")).toEqual(["Any status", "Draft", "Scheduled", "Published"]);
  expect(labels("Type")).toEqual(["News and announcements", "News", "Announcement"]);
});

it("sorts by a heading on the server: ascending, then descending", async () => {
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  expect(listPosts).toHaveBeenLastCalledWith(expect.objectContaining({ sort: undefined }));

  fireEvent.click(screen.getByRole("button", { name: /^Title/ }));
  await waitFor(() => expect(listPosts).toHaveBeenLastCalledWith(expect.objectContaining({ sort: "title" })));
  expect(window.location.search).toContain("sort=title");

  fireEvent.click(screen.getByRole("button", { name: /^Title/ }));
  await waitFor(() => expect(listPosts).toHaveBeenLastCalledWith(expect.objectContaining({ sort: "-title" })));

  for (const [heading, key] of [
    ["Type", "kind"],
    ["Status", "status"],
    ["Published", "published_at"],
    ["Goes out", "publish_at"],
    ["Last changed", "updated_at"],
  ]) {
    fireEvent.click(screen.getByRole("button", { name: new RegExp(`^${heading}`) }));
    await waitFor(() => expect(listPosts).toHaveBeenLastCalledWith(expect.objectContaining({ sort: key })));
  }
});

it("opens a post from its row, but not when the row is ticked", async () => {
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  fireEvent.click(screen.getByLabelText("Select Sports day results"));
  expect(push).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Sports day results"));
  expect(push).toHaveBeenCalledWith("/website/posts/p1");
});

it("deletes the ticked posts after a confirmation", async () => {
  bulkDeletePosts.mockResolvedValue({ deleted: 2, failed: [] });
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument();

  fireEvent.click(screen.getByLabelText("Select every post on this page"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  expect(screen.getByText("Delete 2 posts?")).toBeInTheDocument();
  expect(bulkDeletePosts).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
  await waitFor(() => expect(bulkDeletePosts).toHaveBeenCalledWith(["p1", "p2"]));
  await waitFor(() => expect(screen.queryByText("Delete 2 posts?")).not.toBeInTheDocument());
  expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument();
});

it("deletes nothing when the confirmation is cancelled", async () => {
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  fireEvent.click(screen.getByLabelText("Select Sports day results"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByText("Delete 1 post?")).not.toBeInTheDocument();
  expect(bulkDeletePosts).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Delete (1)" })).toBeInTheDocument();
});

it("lists the posts a bulk delete refused, with the reason", async () => {
  bulkDeletePosts.mockResolvedValue({
    deleted: 1,
    failed: [{ id: "p2", label: "School closed on Friday (kept)", reason: "It is linked from the home page." }],
  });
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  fireEvent.click(screen.getByLabelText("Select every post on this page"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));

  expect(await screen.findByText(/1 post could not be deleted/)).toBeInTheDocument();
  expect(screen.getByText("School closed on Friday (kept)")).toBeInTheDocument();
  expect(screen.getByText(/It is linked from the home page\./)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByText(/could not be deleted/)).not.toBeInTheDocument();
});

it("shows the error inside the dialog when the delete fails", async () => {
  bulkDeletePosts.mockRejectedValue(new Error("The connection was lost."));
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  fireEvent.click(screen.getByLabelText("Select Sports day results"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
  expect(await screen.findByText("The connection was lost.")).toBeInTheDocument();
  expect(screen.getByText("Delete 1 post?")).toBeInTheDocument();
});

it("hides New post and the tick boxes from someone who may only read", async () => {
  PERMS.clear();
  PERMS.add("read");
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  expect(screen.queryByRole("button", { name: /New post/ })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Select Sports day results")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Select every post on this page")).not.toBeInTheDocument();
});

it("goes to the new post form", async () => {
  render(<PostListContent />);
  await screen.findByText("Sports day results");
  fireEvent.click(screen.getByRole("button", { name: /New post/ }));
  expect(push).toHaveBeenCalledWith("/website/posts/new");
});

it("says so when nothing matches, and when there is nothing yet", async () => {
  listPosts.mockResolvedValue({ items: [], total: 0, page: 1, size: 25, pages: 1 });
  const { unmount } = render(<PostListContent />);
  expect(await screen.findByText("No posts yet. Write the first piece of news.")).toBeInTheDocument();
  unmount();

  mockSearchParams.set("q", "zzz");
  render(<PostListContent />);
  expect(await screen.findByText("No posts match these filters.")).toBeInTheDocument();
});
