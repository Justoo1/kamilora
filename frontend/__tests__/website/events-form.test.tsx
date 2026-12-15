/**
 * The event form (`/website/events/new`, `/website/events/[id]`) against a
 * mocked data layer: the date and time rules (the server's
 * `check_event_times`), the address that follows the title, API messages
 * under their fields, what an edit sends, and who may put an event on the
 * site or change one that is.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { EventForm, eventTimeProblems } from "@/components/website/events/EventForm";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/website";
import type { WebEvent } from "@/lib/website";

const PERMS = new Set<string>();
const mockParams: { id?: string } = {};
const push = jest.fn();

jest.mock("@/lib/website", () => ({
  ...jest.requireActual("@/lib/website"),
  fetchSiteState: jest.fn(),
  fetchEvent: jest.fn(),
  createEvent: jest.fn(),
  updateEvent: jest.fn(),
  deleteEvent: jest.fn(),
}));
jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: ({ resModel, resId }: { resModel: string; resId: string }) => (
    <div data-testid="chatter">{`${resModel}:${resId}`}</div>
  ),
}));
jest.mock("@/components/shared/RichTextEditor", () => ({
  RichTextEditor: ({
    value,
    onChange,
    readOnly,
    ariaLabel,
  }: {
    value: string;
    onChange: (html: string) => void;
    readOnly?: boolean;
    ariaLabel?: string;
  }) => (
    <textarea aria-label={ariaLabel} value={value} disabled={readOnly} onChange={(e) => onChange(e.target.value)} />
  ),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => mockParams,
  usePathname: () => "/website/events",
  useSearchParams: () => new URLSearchParams(),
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

const fetchEvent = api.fetchEvent as jest.Mock;
const createEvent = api.createEvent as jest.Mock;
const updateEvent = api.updateEvent as jest.Mock;
const deleteEvent = api.deleteEvent as jest.Mock;

function event(overrides: Partial<WebEvent> = {}): WebEvent {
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
    summary: "Come and see the school.",
    is_published: false,
    is_past: false,
    cover: null,
    updated_at: "2026-03-02T10:00:00Z",
    description: "<p>All welcome.</p>",
    public_url: null,
    ...overrides,
  };
}

/** A mutation's answer, which the form's re-read of the event then also gets. */
function answers(mock: jest.Mock, saved: WebEvent) {
  mock.mockImplementation(() => {
    fetchEvent.mockResolvedValue(saved);
    return Promise.resolve(saved);
  });
}

const fieldError = (fields: Record<string, string>) =>
  new ApiError("Validation failed", 422, "validation_error", { fields });

const input = (label: RegExp | string) => screen.getByLabelText(label) as HTMLInputElement;
const title = () => input(/^Title/);
const address = () => input(/^Address/);
const type = (el: HTMLElement, value: string) => fireEvent.change(el, { target: { value } });
const save = (name = "Save event") => fireEvent.click(screen.getByRole("button", { name }));

async function openNew() {
  delete mockParams.id;
  render(<EventForm />);
  await screen.findByRole("heading", { name: "New event" });
}

async function openExisting(overrides: Partial<WebEvent> = {}) {
  mockParams.id = "e1";
  fetchEvent.mockResolvedValue(event(overrides));
  render(<EventForm />);
  await screen.findByRole("heading", { name: overrides.title ?? "Open day" });
}

beforeEach(() => {
  jest.clearAllMocks();
  delete mockParams.id;
  PERMS.clear();
  ["read", "create", "update", "delete", "publish"].forEach((p) => PERMS.add(p));
  (api.fetchSiteState as jest.Mock).mockResolvedValue({
    exists: true,
    site: { id: "s1", name: "Our school" },
    suggested_name: "",
    base_domain: null,
  });
});

describe("eventTimeProblems (the server's check_event_times)", () => {
  const ok = { is_all_day: true, start_date: "2026-05-02", end_date: "", start_time: "", end_time: "" };

  it("accepts an all-day event with no end, or an end on or after the start", () => {
    expect(eventTimeProblems(ok)).toEqual({});
    expect(eventTimeProblems({ ...ok, end_date: "2026-05-02" })).toEqual({});
    expect(eventTimeProblems({ ...ok, end_date: "2026-05-09" })).toEqual({});
  });

  it("needs a start date", () => {
    expect(eventTimeProblems({ ...ok, start_date: "" })).toEqual({ start_date: "Start date is required." });
  });

  it("refuses an end date before the start date", () => {
    expect(eventTimeProblems({ ...ok, end_date: "2026-05-01" })).toEqual({
      end_date: "End date must be on or after Start date.",
    });
  });

  it("needs a start time unless the event is all day", () => {
    expect(eventTimeProblems({ ...ok, is_all_day: false })).toEqual({ start_time: "Start time is required." });
    // Times on an all-day event are ignored, as the server drops them.
    expect(eventTimeProblems({ ...ok, start_time: "10:00", end_time: "09:00" })).toEqual({});
  });

  it("wants the end time after the start time on the same day only", () => {
    const timed = { ...ok, is_all_day: false, start_time: "10:00" };
    expect(eventTimeProblems({ ...timed, end_time: "09:00" })).toEqual({
      end_time: "End time must be after Start time.",
    });
    expect(eventTimeProblems({ ...timed, end_time: "10:00" })).toEqual({
      end_time: "End time must be after Start time.",
    });
    expect(eventTimeProblems({ ...timed, end_date: "2026-05-02", end_time: "09:00" })).toEqual({
      end_time: "End time must be after Start time.",
    });
    expect(eventTimeProblems({ ...timed, end_time: "10:01" })).toEqual({});
    // Overnight: ends the next morning, earlier on the clock.
    expect(eventTimeProblems({ ...timed, end_date: "2026-05-03", end_time: "09:00" })).toEqual({});
  });
});

describe("a new event", () => {
  it("needs a title and a start date, and says so under each field", async () => {
    await openNew();
    save();
    expect(await screen.findByText("Title is required.")).toBeInTheDocument();
    expect(title().parentElement).toHaveTextContent("Title is required.");
    expect(input(/^Start date/).parentElement).toHaveTextContent("Start date is required.");
    expect(createEvent).not.toHaveBeenCalled();
  });

  it("puts the end-before-start message under the end date", async () => {
    await openNew();
    type(title(), "Open day");
    type(input(/^Start date/), "2026-05-02");
    type(input(/^End date/), "2026-05-01");
    save();
    const message = await screen.findByText("End date must be on or after Start date.");
    expect(input(/^End date/).parentElement).toContainElement(message);
    expect(input(/^Start date/).parentElement).not.toHaveTextContent("must be");
    expect(createEvent).not.toHaveBeenCalled();

    // Fixing the date clears the message (CB-20).
    type(input(/^End date/), "2026-05-03");
    expect(screen.queryByText("End date must be on or after Start date.")).not.toBeInTheDocument();
  });

  it("shows the time fields only when the event is not all day, and needs a start time", async () => {
    await openNew();
    expect(screen.getByLabelText("All day")).toBeChecked();
    expect(screen.queryByLabelText(/^Start time/)).not.toBeInTheDocument();

    type(title(), "Open day");
    type(input(/^Start date/), "2026-05-02");
    fireEvent.click(screen.getByLabelText("All day"));
    expect(input(/^Start time/)).toBeInTheDocument();
    expect(input(/^End time/)).toBeInTheDocument();

    save();
    const message = await screen.findByText("Start time is required.");
    expect(input(/^Start time/).parentElement).toContainElement(message);
    expect(createEvent).not.toHaveBeenCalled();
  });

  it("refuses an end time that is not after the start time on the same day", async () => {
    await openNew();
    type(title(), "Open day");
    type(input(/^Start date/), "2026-05-02");
    fireEvent.click(screen.getByLabelText("All day"));
    type(input(/^Start time/), "10:00");
    type(input(/^End time/), "09:30");
    save();
    const message = await screen.findByText("End time must be after Start time.");
    expect(input(/^End time/).parentElement).toContainElement(message);
    expect(createEvent).not.toHaveBeenCalled();
  });

  it("lists every problem at once", async () => {
    await openNew();
    type(address(), "Bad Address");
    type(input(/^Start date/), "2026-05-02");
    type(input(/^End date/), "2026-04-30");
    fireEvent.click(screen.getByLabelText("All day"));
    save();
    expect(await screen.findByText("Title is required.")).toBeInTheDocument();
    expect(screen.getByText("Address can only have lowercase letters, digits and hyphens.")).toBeInTheDocument();
    expect(screen.getByText("End date must be on or after Start date.")).toBeInTheDocument();
    expect(screen.getByText("Start time is required.")).toBeInTheDocument();
  });

  it("makes the address from the title until someone types their own", async () => {
    await openNew();
    type(title(), "Founders' Week 2026");
    expect(address().value).toBe("founders-week-2026");
    expect(screen.getByText("/events/founders-week-2026")).toBeInTheDocument();
    type(address(), "founders");
    type(title(), "Something else");
    expect(address().value).toBe("founders");
  });

  it("sends an all-day event with no times", async () => {
    createEvent.mockResolvedValue(event({ id: "e9" }));
    await openNew();
    type(title(), "  Founders week ");
    type(input(/^Start date/), "2026-05-04");
    type(input(/^End date/), "2026-05-08");
    type(input("Location"), " Main hall ");
    type(input("Summary"), "A week of events.");
    type(input("Description"), "<p>Details to follow.</p>");
    save();
    await waitFor(() => expect(createEvent).toHaveBeenCalledTimes(1));
    expect(createEvent.mock.calls[0][0]).toEqual({
      title: "Founders week",
      slug: "founders-week",
      is_all_day: true,
      start_date: "2026-05-04",
      end_date: "2026-05-08",
      start_time: null,
      end_time: null,
      location: "Main hall",
      summary: "A week of events.",
      description: "<p>Details to follow.</p>",
      cover_media_id: null,
      is_published: false,
    });
    await waitFor(() => expect(push).toHaveBeenCalledWith("/website/events/e9"));
  });

  it("sends a timed event's times, and can put it on the site", async () => {
    createEvent.mockResolvedValue(event({ id: "e9" }));
    await openNew();
    type(title(), "Open day");
    type(input(/^Start date/), "2026-05-02");
    fireEvent.click(screen.getByLabelText("All day"));
    type(input(/^Start time/), "09:00");
    type(input(/^End time/), "12:30");
    fireEvent.click(screen.getByLabelText("Show on the site"));
    save();
    await waitFor(() => expect(createEvent).toHaveBeenCalledTimes(1));
    expect(createEvent.mock.calls[0][0]).toMatchObject({
      is_all_day: false,
      start_date: "2026-05-02",
      end_date: null,
      start_time: "09:00",
      end_time: "12:30",
      is_published: true,
    });
  });

  it("shows the server's messages under the fields they name", async () => {
    createEvent.mockRejectedValue(
      fieldError({
        slug: "The event 'Open day 2025' already has the address 'open-day'.",
        end_date: "End date must be on or after Start date.",
        is_published: "You can save this event, but only a manager can publish it.",
      }),
    );
    await openNew();
    type(title(), "Open day");
    type(input(/^Start date/), "2026-05-02");
    save();

    const slugMessage = await screen.findByText("The event 'Open day 2025' already has the address 'open-day'.");
    expect(address().parentElement).toContainElement(slugMessage);
    expect(input(/^End date/).parentElement).toHaveTextContent("End date must be on or after Start date.");
    expect(screen.getByLabelText("Show on the site").closest("div")!.parentElement).toHaveTextContent(
      "You can save this event, but only a manager can publish it.",
    );
    // Nothing is repeated in a banner above the form.
    expect(screen.getAllByText(/already has the address/)).toHaveLength(1);
  });

  it("won't let someone without the publish right put it on the site, and says why", async () => {
    PERMS.delete("publish");
    await openNew();
    expect(screen.getByLabelText("Show on the site")).toBeDisabled();
    expect(
      screen.getByText("Only someone who may publish can put an event on the site or take it off."),
    ).toBeInTheDocument();
    // The rest of the form is theirs to fill in.
    expect(title()).toBeEnabled();
    expect(screen.getByRole("button", { name: "Save event" })).toBeEnabled();
  });

  it("is refused to someone who may not create", async () => {
    PERMS.delete("create");
    render(<EventForm />);
    await waitFor(() => expect(screen.queryByText("Loading…")).not.toBeInTheDocument());
    expect(screen.queryByLabelText(/^Title/)).not.toBeInTheDocument();
  });
});

describe("an existing event", () => {
  it("shows when it is, whether it is on the site, and its audit trail", async () => {
    await openExisting();
    expect(screen.getByText("Not on the site")).toBeInTheDocument();
    expect(screen.getByText("d:2026-05-02, 09:00 to 12:30")).toBeInTheDocument();
    expect(screen.getByTestId("chatter")).toHaveTextContent("web_events:e1");
    expect(input(/^Start time/).value).toBe("09:00");
    expect(screen.queryByRole("link", { name: /View on site/ })).not.toBeInTheDocument();
  });

  it("marks an event that is over", async () => {
    await openExisting({ is_past: true, start_date: "2026-01-12" });
    expect(screen.getByText("Past")).toBeInTheDocument();
    expect(screen.getByText(/This event is over\./)).toBeInTheDocument();
  });

  it("links to the event on the site when it is there", async () => {
    await openExisting({ is_published: true, public_url: "https://school.example/events/open-day" });
    expect(screen.getByText("On the site")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View on site/ })).toHaveAttribute(
      "href",
      "https://school.example/events/open-day",
    );
  });

  it("keeps Save off until something changes, then sends only what changed", async () => {
    answers(updateEvent, event({ end_date: "2026-05-03", location: null }));
    await openExisting();
    const button = screen.getByRole("button", { name: "Save changes" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "Nothing has changed yet");

    type(input(/^End date/), "2026-05-03");
    type(input("Location"), "");
    fireEvent.click(button);
    await waitFor(() =>
      expect(updateEvent).toHaveBeenCalledWith("e1", { end_date: "2026-05-03", location: null }),
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled());
  });

  it("checks the dates on an edit too", async () => {
    await openExisting();
    type(input(/^End date/), "2026-05-01");
    save("Save changes");
    expect(await screen.findByText("End date must be on or after Start date.")).toBeInTheDocument();
    type(input(/^End date/), "");
    type(input(/^End time/), "08:00");
    save("Save changes");
    expect(await screen.findByText("End time must be after Start time.")).toBeInTheDocument();
    expect(updateEvent).not.toHaveBeenCalled();
  });

  it("clears the times when an event becomes all day", async () => {
    answers(updateEvent, event({ is_all_day: true, start_time: null, end_time: null }));
    await openExisting();
    fireEvent.click(screen.getByLabelText("All day"));
    save("Save changes");
    await waitFor(() =>
      expect(updateEvent).toHaveBeenCalledWith("e1", { is_all_day: true, start_time: null, end_time: null }),
    );
  });

  it("lets someone with the publish right take it off the site", async () => {
    answers(updateEvent, event({ is_published: false }));
    await openExisting({ is_published: true, public_url: "https://school.example/events/open-day" });
    const box = screen.getByLabelText("Show on the site");
    expect(box).toBeEnabled();
    fireEvent.click(box);
    save("Save changes");
    await waitFor(() => expect(updateEvent).toHaveBeenCalledWith("e1", { is_published: false }));
  });

  it("lets someone without the publish right edit an event that is not on the site, but not publish it", async () => {
    PERMS.delete("publish");
    await openExisting();
    expect(title()).toBeEnabled();
    expect(screen.getByLabelText("Show on the site")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeInTheDocument();
  });

  it("makes an event on the site read-only for someone without the publish right, and says why", async () => {
    PERMS.delete("publish");
    await openExisting({ is_published: true, public_url: "https://school.example/events/open-day" });
    expect(
      screen.getByText("This event is on the site, so only someone who may publish can change it."),
    ).toBeInTheDocument();
    expect(title()).toBeDisabled();
    expect(input(/^Start date/)).toBeDisabled();
    expect(input("Description")).toBeDisabled();
    expect(screen.getByLabelText("Show on the site")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });

  it("makes any event read-only for someone who may not update", async () => {
    PERMS.delete("update");
    await openExisting();
    expect(screen.getByText("You can read this event but not change it.")).toBeInTheDocument();
    expect(title()).toBeDisabled();
  });

  it("shows a server refusal that belongs to no field above the form", async () => {
    updateEvent.mockRejectedValue(new ApiError("This event is public. Only a manager can change it.", 403));
    await openExisting();
    type(title(), "Open day 2026");
    save("Save changes");
    expect(await screen.findByText("This event is public. Only a manager can change it.")).toBeInTheDocument();
  });

  it("says so when the event does not exist", async () => {
    mockParams.id = "gone";
    fetchEvent.mockRejectedValue(new ApiError("Event not found", 404));
    render(<EventForm />);
    expect(await screen.findByText(/exist or was deleted\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to\s*Events/ })).toHaveAttribute("href", "/website/events");
    expect(fetchEvent).toHaveBeenCalledTimes(1);
  });

  it("deletes after a confirmation and goes back to the list", async () => {
    deleteEvent.mockResolvedValue(undefined);
    await openExisting();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText("Delete Open day?")).toBeInTheDocument();
    expect(deleteEvent).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
    await waitFor(() => expect(deleteEvent).toHaveBeenCalledWith("e1"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/website/events"));
  });

  it("hides Delete from someone who may not delete", async () => {
    PERMS.delete("delete");
    await openExisting();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });
});
