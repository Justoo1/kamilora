/**
 * The post form (`/website/posts/new`, `/website/posts/[id]`) against a
 * mocked data layer: validation, the address that follows the title, API
 * messages under their fields, what an edit sends, and who may publish,
 * schedule (company time, in the future) and unpublish (with a reason).
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { PostForm } from "@/components/website/posts/PostForm";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/website";
import type { Post } from "@/lib/website";

const PERMS = new Set<string>();
const mockParams: { id?: string } = {};
const push = jest.fn();

jest.mock("@/lib/website", () => ({
  ...jest.requireActual("@/lib/website"),
  fetchSiteState: jest.fn(),
  fetchPost: jest.fn(),
  createPost: jest.fn(),
  updatePost: jest.fn(),
  publishPost: jest.fn(),
  unpublishPost: jest.fn(),
  deletePost: jest.fn(),
}));
jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: ({ resModel, resId }: { resModel: string; resId: string }) => (
    <div data-testid="chatter">{`${resModel}:${resId}`}</div>
  ),
}));
jest.mock("@/components/shared/AiDraftButton", () => ({ AiDraftButton: () => null }));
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
  usePathname: () => "/website/posts",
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

const fetchPost = api.fetchPost as jest.Mock;
const createPost = api.createPost as jest.Mock;
const updatePost = api.updatePost as jest.Mock;
const publishPost = api.publishPost as jest.Mock;
const unpublishPost = api.unpublishPost as jest.Mock;
const deletePost = api.deletePost as jest.Mock;

function post(overrides: Partial<Post> = {}): Post {
  return {
    id: "p1",
    title: "Sports day results",
    slug: "sports-day-results",
    path: "/news/sports-day-results",
    kind: "news",
    excerpt: "Blue house won.",
    is_pinned: false,
    status: "draft",
    publish_at: null,
    published_at: null,
    author: { id: "u1", name: "Ama Owusu" },
    cover: null,
    updated_at: "2026-03-02T10:00:00Z",
    body: "<p>Blue house won the cup.</p>",
    seo_description: null,
    public_url: null,
    ...overrides,
  };
}

/** A mutation's answer, which the form's re-read of the post then also gets. */
function answers(mock: jest.Mock, saved: Post) {
  mock.mockImplementation(() => {
    fetchPost.mockResolvedValue(saved);
    return Promise.resolve(saved);
  });
}

const fieldError = (fields: Record<string, string>) =>
  new ApiError("Validation failed", 422, "validation_error", { fields });

const title = () => screen.getByLabelText(/^Title/) as HTMLInputElement;
const address = () => screen.getByLabelText(/^Address/) as HTMLInputElement;
const text = () => screen.getByLabelText("Text") as HTMLTextAreaElement;
const type = (el: HTMLElement, value: string) => fireEvent.change(el, { target: { value } });

async function openNew() {
  delete mockParams.id;
  render(<PostForm />);
  await screen.findByRole("heading", { name: "New post" });
}

async function openExisting(overrides: Partial<Post> = {}) {
  mockParams.id = "p1";
  fetchPost.mockResolvedValue(post(overrides));
  render(<PostForm />);
  await screen.findByRole("heading", { name: overrides.title ?? "Sports day results" });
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

describe("a new post", () => {
  it("needs a title, and says so under the field without calling the server", async () => {
    await openNew();
    type(title(), "   ");
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText("Title is required.")).toBeInTheDocument();
    expect(title().closest("div")).toHaveTextContent("Title is required.");
    expect(createPost).not.toHaveBeenCalled();

    type(title(), "Open day");
    expect(screen.queryByText("Title is required.")).not.toBeInTheDocument();
  });

  it("makes the address from the title until someone types their own", async () => {
    await openNew();
    type(title(), "Sports Day & Prize Giving 2026");
    expect(address().value).toBe("sports-day-prize-giving-2026");
    expect(screen.getByText("/news/sports-day-prize-giving-2026")).toBeInTheDocument();

    type(address(), "prize-giving");
    type(title(), "Something else entirely");
    expect(address().value).toBe("prize-giving");
    expect(screen.getByText("/news/prize-giving")).toBeInTheDocument();
  });

  it("leaves the address to the server when the title gives a word the site keeps", async () => {
    createPost.mockResolvedValue(post({ id: "p9" }));
    await openNew();
    type(title(), "News");
    expect(address().value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(createPost).toHaveBeenCalled());
    expect(createPost.mock.calls[0][0]).toMatchObject({ title: "News", slug: null });
  });

  it("refuses an address with anything but lowercase letters, digits and hyphens", async () => {
    await openNew();
    type(title(), "Open day");
    type(address(), "open day!");
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(
      await screen.findByText("Address can only have lowercase letters, digits and hyphens."),
    ).toBeInTheDocument();
    expect(createPost).not.toHaveBeenCalled();

    type(address(), "events");
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText("Address 'events' is used by the site itself.")).toBeInTheDocument();
    expect(createPost).not.toHaveBeenCalled();
  });

  it("lists every problem at once", async () => {
    await openNew();
    type(address(), "Bad Address");
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText("Title is required.")).toBeInTheDocument();
    expect(screen.getByText("Address can only have lowercase letters, digits and hyphens.")).toBeInTheDocument();
  });

  it("sends the whole post, trimmed, and opens it once saved", async () => {
    createPost.mockResolvedValue(post({ id: "p9" }));
    await openNew();
    type(title(), "  Open day  ");
    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "announcement" } });
    type(screen.getByLabelText("Summary"), " Come and see the school. ");
    type(text(), "<p>All welcome.</p>");
    fireEvent.click(screen.getByLabelText("Pinned"));
    type(screen.getByLabelText("Search description"), "Open day at the school");
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));

    await waitFor(() => expect(createPost).toHaveBeenCalledTimes(1));
    expect(createPost.mock.calls[0][0]).toEqual({
      title: "Open day",
      slug: "open-day",
      kind: "announcement",
      excerpt: "Come and see the school.",
      body: "<p>All welcome.</p>",
      cover_media_id: null,
      is_pinned: true,
      seo_description: "Open day at the school",
    });
    await waitFor(() => expect(push).toHaveBeenCalledWith("/website/posts/p9"));
  });

  it("shows the server's messages under the fields they name", async () => {
    createPost.mockRejectedValue(
      fieldError({
        slug: "The post 'Open day 2025' already has the address 'open-day'.",
        excerpt: "Summary must be 400 characters or fewer.",
      }),
    );
    await openNew();
    type(title(), "Open day");
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));

    const slugMessage = await screen.findByText("The post 'Open day 2025' already has the address 'open-day'.");
    expect(address().parentElement).toContainElement(slugMessage);
    const excerptMessage = screen.getByText("Summary must be 400 characters or fewer.");
    expect(screen.getByLabelText("Summary").parentElement).toContainElement(excerptMessage);
    // Nothing is repeated in a banner above the form.
    expect(screen.getAllByText(/already has the address/)).toHaveLength(1);

    // Changing a field clears its own message and leaves the other (CB-20).
    type(address(), "open-day-2026");
    expect(screen.queryByText(/already has the address/)).not.toBeInTheDocument();
    expect(screen.getByText("Summary must be 400 characters or fewer.")).toBeInTheDocument();
  });

  it("puts a message that belongs to no field above the form", async () => {
    createPost.mockRejectedValue(new ApiError("Create the website first.", 409));
    await openNew();
    type(title(), "Open day");
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText("Create the website first.")).toBeInTheDocument();
  });

  it("has no publish buttons until it is saved, and no audit trail", async () => {
    await openNew();
    expect(screen.queryByRole("button", { name: "Publish now" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Schedule" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    expect(screen.queryByTestId("chatter")).not.toBeInTheDocument();
  });

  it("is refused to someone who may not create", async () => {
    PERMS.delete("create");
    delete mockParams.id;
    render(<PostForm />);
    await waitFor(() => expect(screen.queryByText("Loading…")).not.toBeInTheDocument());
    expect(screen.queryByRole("heading", { name: "New post" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/^Title/)).not.toBeInTheDocument();
  });
});

describe("an existing post", () => {
  it("shows its status by label and its audit trail", async () => {
    await openExisting();
    expect(screen.getByText("Draft")).toBeInTheDocument();
    expect(screen.getByTestId("chatter")).toHaveTextContent("web_posts:p1");
    expect(address().value).toBe("sports-day-results");
    expect(screen.getByText("/news/sports-day-results")).toBeInTheDocument();
  });

  it("keeps Save off until something changes, then sends only what changed", async () => {
    answers(updatePost, post({ title: "Sports day: the results" }));
    await openExisting();
    const save = screen.getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    expect(save).toHaveAttribute("title", "Nothing has changed yet");

    type(title(), "Sports day: the results");
    // The address of a saved post does not follow its title.
    expect(address().value).toBe("sports-day-results");
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() => expect(updatePost).toHaveBeenCalledWith("p1", { title: "Sports day: the results" }));
    // Clean again once saved (CB-21).
    await waitFor(() => expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled());
    expect(title().value).toBe("Sports day: the results");
  });

  it("needs an address on a saved post", async () => {
    await openExisting();
    type(address(), "");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Address is required.")).toBeInTheDocument();
    expect(updatePost).not.toHaveBeenCalled();
  });

  it("needs text on a post that is public", async () => {
    await openExisting({ status: "published", published_at: "2026-03-01T09:00:00Z" });
    type(text(), "<p></p>");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(
      await screen.findByText("Text is required for a post that is public or scheduled."),
    ).toBeInTheDocument();
    expect(updatePost).not.toHaveBeenCalled();
  });

  it("puts the fields back when the changes are discarded", async () => {
    await openExisting();
    type(title(), "Changed");
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    // The shared unsaved-changes prompt asks first.
    expect(await screen.findByText("You have unsaved changes. Leave this page?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Leave" }));
    await waitFor(() => expect(title().value).toBe("Sports day results"));
  });

  it("says so when the post does not exist", async () => {
    mockParams.id = "gone";
    fetchPost.mockRejectedValue(new ApiError("Post not found", 404));
    render(<PostForm />);
    expect(await screen.findByText(/exist or was deleted\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to\s*News/ })).toHaveAttribute("href", "/website/posts");
    expect(fetchPost).toHaveBeenCalledTimes(1);
  });

  it("deletes after a confirmation and goes back to the list", async () => {
    deletePost.mockResolvedValue(undefined);
    await openExisting();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText("Delete Sports day results?")).toBeInTheDocument();
    expect(deletePost).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
    await waitFor(() => expect(deletePost).toHaveBeenCalledWith("p1"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/website/posts"));
  });

  it("hides Delete from someone who may not delete", async () => {
    PERMS.delete("delete");
    await openExisting();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });
});

describe("publishing", () => {
  it("publishes a draft now, after a confirmation", async () => {
    answers(
      publishPost,
      post({ status: "published", published_at: "2026-03-09T05:30:00Z", public_url: "https://school.example/news/sports-day-results" }),
    );
    await openExisting();
    expect(screen.queryByRole("link", { name: /View on site/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Publish now" }));
    expect(screen.getByText("Publish this post now?")).toBeInTheDocument();
    expect(publishPost).not.toHaveBeenCalled();

    const dialog = screen.getByText("Publish this post now?").closest("div")!.parentElement!;
    fireEvent.click(within(dialog).getByRole("button", { name: "Publish now" }));
    await waitFor(() => expect(publishPost).toHaveBeenCalledWith("p1"));

    expect(await screen.findByText("Published")).toBeInTheDocument();
    expect(screen.getByText(/Published on dt:2026-03-09T05:30:00Z/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View on site/ })).toHaveAttribute(
      "href",
      "https://school.example/news/sports-day-results",
    );
    // A public post is unpublished, not published or scheduled again.
    expect(screen.queryByRole("button", { name: "Publish now" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Schedule" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unpublish" })).toBeInTheDocument();
  });

  it("shows the server's refusal inside the publish dialog", async () => {
    publishPost.mockRejectedValue(fieldError({ body: "Text is required before a post can be published." }));
    await openExisting();
    fireEvent.click(screen.getByRole("button", { name: "Publish now" }));
    const dialog = screen.getByText("Publish this post now?").closest("div")!.parentElement!;
    fireEvent.click(within(dialog).getByRole("button", { name: "Publish now" }));
    expect(
      await within(dialog).findByText("Text is required before a post can be published."),
    ).toBeInTheDocument();
  });

  it("holds publishing back while there are unsaved changes or no text, and says why", async () => {
    await openExisting();
    type(title(), "Changed");
    for (const name of ["Publish now", "Schedule"]) {
      const button = screen.getByRole("button", { name });
      expect(button).toBeDisabled();
      expect(button).toHaveAttribute("title", "Save or discard your changes first.");
    }
  });

  it("won't offer to publish a post with no text", async () => {
    await openExisting({ body: "" });
    const button = screen.getByRole("button", { name: "Publish now" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "Write the text of the post before publishing it.");
  });

  it("hides publish, schedule and unpublish from someone without the publish right", async () => {
    PERMS.delete("publish");
    await openExisting();
    expect(screen.queryByRole("button", { name: "Publish now" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Schedule" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unpublish" })).not.toBeInTheDocument();
    // The draft itself can still be written.
    expect(title()).toBeEnabled();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeInTheDocument();
    expect(
      screen.getByText("You can write and save this draft. Someone who may publish puts it on the site."),
    ).toBeInTheDocument();
  });

  it("makes a public post read-only for someone without the publish right, and says why", async () => {
    PERMS.delete("publish");
    await openExisting({
      status: "published",
      published_at: "2026-03-01T09:00:00Z",
      public_url: "https://school.example/news/sports-day-results",
    });
    expect(
      screen.getByText("This post is on the site, so only someone who may publish can change it."),
    ).toBeInTheDocument();
    expect(title()).toBeDisabled();
    expect(address()).toBeDisabled();
    expect(text()).toBeDisabled();
    expect(screen.getByLabelText("Pinned")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unpublish" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View on site/ })).toBeInTheDocument();
  });

  it("makes a scheduled post read-only for someone without the publish right", async () => {
    PERMS.delete("publish");
    await openExisting({ status: "scheduled", publish_at: "2099-01-01T05:30:00Z" });
    expect(
      screen.getByText("This post is scheduled to go on the site, so only someone who may publish can change it."),
    ).toBeInTheDocument();
    expect(title()).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Cancel schedule" })).not.toBeInTheDocument();
  });

  it("makes any post read-only for someone who may not update", async () => {
    PERMS.delete("update");
    await openExisting();
    expect(screen.getByText("You can read this post but not change it.")).toBeInTheDocument();
    expect(title()).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });
});

describe("scheduling", () => {
  const openSchedule = async () => {
    fireEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await screen.findByText("Schedule this post");
    return screen.getByText("Schedule this post").closest("div")!.parentElement!;
  };

  it("needs a date and a time", async () => {
    await openExisting();
    const dialog = await openSchedule();
    fireEvent.click(within(dialog).getByRole("button", { name: "Schedule" }));
    expect(await within(dialog).findByText("Date is required.")).toBeInTheDocument();
    expect(within(dialog).getByText("Time is required.")).toBeInTheDocument();
    expect(publishPost).not.toHaveBeenCalled();
  });

  it("refuses a time in the past", async () => {
    await openExisting();
    const dialog = await openSchedule();
    type(within(dialog).getByLabelText(/^Date/), "2020-01-01");
    type(within(dialog).getByLabelText(/^Time/), "10:00");
    fireEvent.click(within(dialog).getByRole("button", { name: "Schedule" }));
    expect(await within(dialog).findByText("The publish time must be in the future.")).toBeInTheDocument();
    expect(publishPost).not.toHaveBeenCalled();
  });

  it("sends the time as typed in the company's time zone, with its offset", async () => {
    answers(publishPost, post({ status: "scheduled", publish_at: "2099-01-01T05:30:00Z" }));
    await openExisting();
    const dialog = await openSchedule();
    expect(within(dialog).getByText(/Africa\/Nairobi/)).toBeInTheDocument();
    type(within(dialog).getByLabelText(/^Date/), "2099-01-01");
    type(within(dialog).getByLabelText(/^Time/), "08:30");
    fireEvent.click(within(dialog).getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(publishPost).toHaveBeenCalledWith("p1", "2099-01-01T08:30:00+03:00"));

    // The post now says when it goes out, in the company's format.
    expect(await screen.findByText("This post will be published on dt:2099-01-01T05:30:00Z.")).toBeInTheDocument();
    expect(screen.getByText("Scheduled")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change schedule" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel schedule" })).toBeInTheDocument();
  });

  it("shows the server's refusal inside the dialog, under the time", async () => {
    publishPost.mockRejectedValue(fieldError({ publish_at: "Publish time must include a time zone." }));
    await openExisting();
    const dialog = await openSchedule();
    type(within(dialog).getByLabelText(/^Date/), "2099-01-01");
    type(within(dialog).getByLabelText(/^Time/), "08:30");
    fireEvent.click(within(dialog).getByRole("button", { name: "Schedule" }));
    expect(await within(dialog).findByText("Publish time must include a time zone.")).toBeInTheDocument();
  });

  it("opens on the time a scheduled post already has, in company time", async () => {
    await openExisting({ status: "scheduled", publish_at: "2099-01-01T05:30:00Z" });
    fireEvent.click(screen.getByRole("button", { name: "Change schedule" }));
    const dialog = (await screen.findByText("Change when this post is published")).closest("div")!.parentElement!;
    expect((within(dialog).getByLabelText(/^Date/) as HTMLInputElement).value).toBe("2099-01-01");
    expect((within(dialog).getByLabelText(/^Time/) as HTMLInputElement).value).toBe("08:30");
  });

  it("starts fresh each time it opens", async () => {
    await openExisting();
    let dialog = await openSchedule();
    fireEvent.click(within(dialog).getByRole("button", { name: "Schedule" }));
    await within(dialog).findByText("Date is required.");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    dialog = await openSchedule();
    expect(within(dialog).queryByText("Date is required.")).not.toBeInTheDocument();
  });
});

describe("taking a post off the site", () => {
  const published = {
    status: "published" as const,
    published_at: "2026-03-01T09:00:00Z",
    public_url: "https://school.example/news/sports-day-results",
  };

  it("needs a reason", async () => {
    await openExisting(published);
    fireEvent.click(screen.getByRole("button", { name: "Unpublish" }));
    const dialog = (await screen.findByText("Take this post off the site?")).closest("div")!.parentElement!;
    type(within(dialog).getByLabelText(/^Reason/), "   ");
    fireEvent.click(within(dialog).getByRole("button", { name: "Take off the site" }));
    expect(await within(dialog).findByText("Reason is required.")).toBeInTheDocument();
    expect(unpublishPost).not.toHaveBeenCalled();
    expect(within(dialog).getByLabelText(/^Reason/)).toHaveAttribute("maxlength", "500");
  });

  it("sends the reason and shows the post as a draft again", async () => {
    answers(unpublishPost, post());
    await openExisting(published);
    fireEvent.click(screen.getByRole("button", { name: "Unpublish" }));
    const dialog = (await screen.findByText("Take this post off the site?")).closest("div")!.parentElement!;
    type(within(dialog).getByLabelText(/^Reason/), "  The date was wrong.  ");
    fireEvent.click(within(dialog).getByRole("button", { name: "Take off the site" }));
    await waitFor(() => expect(unpublishPost).toHaveBeenCalledWith("p1", "The date was wrong."));
    expect(await screen.findByText("Draft")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /View on site/ })).not.toBeInTheDocument();
  });

  it("shows the server's refusal inside the dialog", async () => {
    unpublishPost.mockRejectedValue(new ApiError("This post is a draft already.", 409));
    await openExisting(published);
    fireEvent.click(screen.getByRole("button", { name: "Unpublish" }));
    const dialog = (await screen.findByText("Take this post off the site?")).closest("div")!.parentElement!;
    type(within(dialog).getByLabelText(/^Reason/), "Mistake");
    fireEvent.click(within(dialog).getByRole("button", { name: "Take off the site" }));
    expect(await within(dialog).findByText("This post is a draft already.")).toBeInTheDocument();
  });

  it("cancels a schedule the same way", async () => {
    unpublishPost.mockResolvedValue(post());
    await openExisting({ status: "scheduled", publish_at: "2099-01-01T05:30:00Z" });
    fireEvent.click(screen.getByRole("button", { name: "Cancel schedule" }));
    const dialog = (await screen.findByText("Cancel the schedule?")).closest("div")!.parentElement!;
    type(within(dialog).getByLabelText(/^Reason/), "Not ready");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel the schedule" }));
    await waitFor(() => expect(unpublishPost).toHaveBeenCalledWith("p1", "Not ready"));
  });
});
