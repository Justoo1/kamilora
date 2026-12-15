/**
 * The events list (`/website/events`) against a mocked data layer: rows say
 * when the event is and whether it is on the site, in words; events that are
 * over are marked; search, filters and the sorted column go to the server and
 * into the URL; ticked rows are deleted after a confirmation.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { EventListContent } from "@/components/website/events/EventListContent";
import { eventWhenText } from "@/components/website/events/event-labels";
import * as api from "@/lib/website";
import type { EventListItem } from "@/lib/website";

const PERMS = new Set<string>();
const mockSearchParams = new URLSearchParams();
const push = jest.fn();

jest.mock("@/lib/website", () => ({
  ...jest.requireActual("@/lib/website"),
  fetchSiteState: jest.fn(),
  listEvents: jest.fn(),
  bulkDeleteEvents: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({}),
  usePathname: () => "/website/events",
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

const listEvents = api.listEvents as jest.Mock;
const bulkDeleteEvents = api.bulkDeleteEvents as jest.Mock;

function event(overrides: Partial<EventListItem>): EventListItem {
  return {
    id: "e1",
    title: "Open day",
    slug: "open-day",
    path: "/events/open-day",
    is_all_day: false,
    start_date: "2026-05-02",
    end_date: null,
    start_time: "09:00",
    end_time: "12:30",
    location: "Main hall",
    summary: null,
    is_published: true,
    is_past: false,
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
  listEvents.mockResolvedValue({
    items: [
      event({}),
      event({
        id: "e2",
        title: "Founders week",
        slug: "founders-week",
        path: "/events/founders-week",
        is_all_day: true,
        start_date: "2026-01-12",
        end_date: "2026-01-16",
        start_time: null,
        end_time: null,
        location: null,
        is_published: false,
        is_past: true,
      }),
    ],
    total: 2,
    page: 1,
    size: 25,
    pages: 1,
  });
});

it("says when each event is, whether it is on the site, and marks the ones that are over", async () => {
  render(<EventListContent />);
  const upcoming = (await screen.findByText("Open day")).closest("tr")!;
  expect(within(upcoming).getByText("d:2026-05-02, 09:00 to 12:30")).toBeInTheDocument();
  expect(within(upcoming).getByText("Main hall")).toBeInTheDocument();
  expect(within(upcoming).getByText("On the site")).toBeInTheDocument();
  expect(within(upcoming).queryByText("Past")).not.toBeInTheDocument();
  expect(within(upcoming).getByText("dt:2026-03-02T10:00:00Z")).toBeInTheDocument();

  const past = screen.getByText("Founders week").closest("tr")!;
  expect(within(past).getByText("d:2026-01-12 to d:2026-01-16")).toBeInTheDocument();
  expect(within(past).getByText("Not on the site")).toBeInTheDocument();
  expect(within(past).getByText("Past")).toBeInTheDocument();
  // Words, never true/false (CB-17).
  expect(within(past).queryByText(/true|false/)).not.toBeInTheDocument();
});

it("sends the search, filters and sort from the URL with the request", async () => {
  mockSearchParams.set("q", "open");
  mockSearchParams.set("when", "upcoming");
  mockSearchParams.set("published", "no");
  mockSearchParams.set("sort", "start_date");
  mockSearchParams.set("dir", "desc");
  render(<EventListContent />);
  await screen.findByText("Open day");
  expect(listEvents).toHaveBeenCalledWith({
    q: "open",
    when: "upcoming",
    published: false,
    sort: "-start_date",
    page: 1,
    size: 25,
  });
});

it("asks for everything when no filter is chosen, and ignores a made-up one", async () => {
  mockSearchParams.set("when", "someday");
  mockSearchParams.set("published", "maybe");
  render(<EventListContent />);
  await screen.findByText("Open day");
  expect(listEvents).toHaveBeenCalledWith({
    q: undefined,
    when: undefined,
    published: undefined,
    sort: undefined,
    page: 1,
    size: 25,
  });
});

it("puts the search and the filters into the request and the URL", async () => {
  render(<EventListContent />);
  await screen.findByText("Open day");

  fireEvent.change(screen.getByLabelText("Search events"), { target: { value: "hall" } });
  await waitFor(() => expect(listEvents).toHaveBeenLastCalledWith(expect.objectContaining({ q: "hall", page: 1 })));
  expect(window.location.search).toContain("q=hall");

  fireEvent.change(screen.getByLabelText("When"), { target: { value: "past" } });
  await waitFor(() => expect(listEvents).toHaveBeenLastCalledWith(expect.objectContaining({ when: "past" })));
  expect(window.location.search).toContain("when=past");

  fireEvent.change(screen.getByLabelText("On the site"), { target: { value: "yes" } });
  await waitFor(() =>
    expect(listEvents).toHaveBeenLastCalledWith(expect.objectContaining({ published: true, when: "past" })),
  );
  expect(window.location.search).toContain("published=yes");
});

it("offers the filter choices in words", async () => {
  render(<EventListContent />);
  await screen.findByText("Open day");
  const labels = (name: string) =>
    within(screen.getByLabelText(name)).getAllByRole("option").map((o) => o.textContent);
  expect(labels("When")).toEqual(["Upcoming and past", "Upcoming", "Past"]);
  expect(labels("On the site")).toEqual(["On the site or not", "On the site", "Not on the site"]);
});

it("sorts by a heading on the server: ascending, then descending", async () => {
  render(<EventListContent />);
  await screen.findByText("Open day");

  fireEvent.click(screen.getByRole("button", { name: /^Title/ }));
  await waitFor(() => expect(listEvents).toHaveBeenLastCalledWith(expect.objectContaining({ sort: "title" })));
  expect(window.location.search).toContain("sort=title");
  fireEvent.click(screen.getByRole("button", { name: /^Title/ }));
  await waitFor(() => expect(listEvents).toHaveBeenLastCalledWith(expect.objectContaining({ sort: "-title" })));

  for (const [heading, key] of [
    ["When", "start_date"],
    ["Location", "location"],
    ["On the site", "is_published"],
    ["Last changed", "updated_at"],
  ]) {
    fireEvent.click(screen.getByRole("button", { name: new RegExp(`^${heading}`) }));
    await waitFor(() => expect(listEvents).toHaveBeenLastCalledWith(expect.objectContaining({ sort: key })));
  }
});

it("opens an event from its row, but not when the row is ticked", async () => {
  render(<EventListContent />);
  await screen.findByText("Open day");
  fireEvent.click(screen.getByLabelText("Select Open day"));
  expect(push).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Open day"));
  expect(push).toHaveBeenCalledWith("/website/events/e1");
});

it("deletes the ticked events after a confirmation", async () => {
  bulkDeleteEvents.mockResolvedValue({ deleted: 1, failed: [] });
  render(<EventListContent />);
  await screen.findByText("Open day");
  fireEvent.click(screen.getByLabelText("Select Founders week"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
  expect(screen.getByText("Delete 1 event?")).toBeInTheDocument();
  expect(bulkDeleteEvents).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
  await waitFor(() => expect(bulkDeleteEvents).toHaveBeenCalledWith(["e2"]));
  await waitFor(() => expect(screen.queryByText("Delete 1 event?")).not.toBeInTheDocument());
  expect(screen.queryByRole("button", { name: /^Delete \(/ })).not.toBeInTheDocument();
});

it("lists the events a bulk delete refused, with the reason", async () => {
  bulkDeleteEvents.mockResolvedValue({
    deleted: 0,
    failed: [
      { id: "e1", label: "Open day (kept)", reason: "It is shown on the home page." },
      { id: "e2", label: "Founders week (kept)", reason: "Not allowed." },
    ],
  });
  render(<EventListContent />);
  await screen.findByText("Open day");
  fireEvent.click(screen.getByLabelText("Select every event on this page"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));

  expect(await screen.findByText(/2 events could not be deleted/)).toBeInTheDocument();
  expect(screen.getByText("Open day (kept)")).toBeInTheDocument();
  expect(screen.getByText(/It is shown on the home page\./)).toBeInTheDocument();
  expect(screen.getByText("Founders week (kept)")).toBeInTheDocument();
});

it("hides New event and the tick boxes from someone who may only read", async () => {
  PERMS.clear();
  PERMS.add("read");
  render(<EventListContent />);
  await screen.findByText("Open day");
  expect(screen.queryByRole("button", { name: /New event/ })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Select Open day")).not.toBeInTheDocument();
});

it("goes to the new event form", async () => {
  render(<EventListContent />);
  await screen.findByText("Open day");
  fireEvent.click(screen.getByRole("button", { name: /New event/ }));
  expect(push).toHaveBeenCalledWith("/website/events/new");
});

describe("eventWhenText", () => {
  const fmt = (iso: string) => `d:${iso}`;
  const base = { is_all_day: true, start_date: "2026-05-02", end_date: null, start_time: null, end_time: null };

  it("covers one day, several days, and timed events", () => {
    expect(eventWhenText(base, fmt)).toBe("d:2026-05-02 (all day)");
    expect(eventWhenText({ ...base, end_date: "2026-05-02" }, fmt)).toBe("d:2026-05-02 (all day)");
    expect(eventWhenText({ ...base, end_date: "2026-05-04" }, fmt)).toBe("d:2026-05-02 to d:2026-05-04");
    expect(eventWhenText({ ...base, is_all_day: false, start_time: "09:00" }, fmt)).toBe("d:2026-05-02, 09:00");
    expect(eventWhenText({ ...base, is_all_day: false, start_time: "09:00", end_time: "10:00" }, fmt)).toBe(
      "d:2026-05-02, 09:00 to 10:00",
    );
    expect(
      eventWhenText(
        { is_all_day: false, start_date: "2026-05-02", end_date: "2026-05-03", start_time: "18:00", end_time: "08:00" },
        fmt,
      ),
    ).toBe("d:2026-05-02, 18:00 to d:2026-05-03, 08:00");
  });
});
