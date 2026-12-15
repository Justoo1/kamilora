/**
 * The page editor (`/website/pages/[id]`) against a mocked data layer: the
 * draft saves itself after a pause and never while a block has something to
 * fix, undo brings a change back, Publish saves first, someone else's save
 * stops this one, and a reader can look but not change.
 */

import { act, fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AUTOSAVE_MS, PageEditor } from "@/components/website/editor/PageEditor";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/website";
import type { PreviewData, WebPage } from "@/lib/website";

const PERMS = new Set<string>();
const push = jest.fn();
const mockToast = jest.fn();

jest.mock("@/lib/website", () => ({
  ...jest.requireActual("@/lib/website"),
  fetchSiteState: jest.fn(),
  fetchPage: jest.fn(),
  fetchPreview: jest.fn(),
  fetchSources: jest.fn(),
  fetchFormOptions: jest.fn(),
  fetchPageOptions: jest.fn(),
  savePageContent: jest.fn(),
  publishPage: jest.fn(),
  unpublishPage: jest.fn(),
  discardPageDraft: jest.fn(),
  deletePage: jest.fn(),
  listPageVersions: jest.fn(),
  restorePageVersion: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({ id: "pg1" }),
  usePathname: () => "/website/pages/pg1",
  useSearchParams: () => new URLSearchParams(),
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
jest.mock("@/components/shared/AiDraftButton", () => ({ AiDraftButton: () => null }));
jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => <div>history panel</div> }));
jest.mock("@/components/website/MediaPicker", () => ({
  MediaField: () => <div>media field</div>,
  MediaPicker: () => null,
  MediaThumb: () => null,
  thumbUrl: () => null,
}));

const fetchPage = api.fetchPage as jest.Mock;
const savePageContent = api.savePageContent as jest.Mock;
const publishPage = api.publishPage as jest.Mock;
const discardPageDraft = api.discardPageDraft as jest.Mock;
const listPageVersions = api.listPageVersions as jest.Mock;
const restorePageVersion = api.restorePageVersion as jest.Mock;

const SECTION = { background: "none", background_media_id: null, width: "normal", spacing: "normal", anchor: null, hidden: false };
const HERO = { id: "b1", type: "hero", eyebrow: null, heading: "Welcome to Hilltop", text: null, media_id: null, layout: "centre", primary: null, secondary: null, section: SECTION };
const VIDEO = { id: "b2", type: "video", heading: null, url: "", provider: null, video_id: null, caption: null, section: SECTION };

function page(overrides: Partial<WebPage> = {}): WebPage {
  return {
    id: "pg1",
    title: "Home",
    slug: "home",
    path: "/",
    is_home: true,
    status: "draft",
    has_unpublished_changes: true,
    block_count: 1,
    published_at: null,
    updated_at: "2026-12-01T10:00:00Z",
    updated_by: null,
    draft_content: [HERO],
    media: {},
    seo_title: null,
    seo_description: null,
    share_image: null,
    no_index: false,
    published_by: null,
    version_count: 0,
    public_url: null,
    ...overrides,
  };
}

const PREVIEW = {
  site: {
    name: "Hilltop School",
    tagline: null,
    primary_host: null,
    theme: { primary: "#1d4ed8", accent: "#f59e0b", background: "#ffffff", text: "#111827", fonts: "modern", buttons: "rounded", header: "light" },
    on_primary: "#ffffff",
    on_accent: "#111827",
    logo: null,
    logo_url: null,
    favicon_url: null,
    contact: { address: null, phone: null, email: null, hours: null },
    social: {},
    footer_text: null,
    seo_title: null,
    seo_description: null,
    share_image_url: null,
    verification_tag: null,
    announcement_text: null,
    announcement_link: null,
    maintenance: false,
    maintenance_message: null,
    header_nav: [],
    footer_nav: [],
    has_news: false,
    has_events: false,
    time_zone: "Africa/Accra",
    turnstile_site_key: null,
  },
  news: [],
  events: [],
  forms: {},
  sources: {},
} as unknown as PreviewData;

async function open(initial: WebPage = page()) {
  fetchPage.mockResolvedValue(initial);
  render(<PageEditor />);
  await screen.findByRole("heading", { level: 1, name: initial.title });
  await screen.findByTestId("page-preview");
}

const heading = () => screen.getByLabelText(/^Heading/) as HTMLInputElement;
const wait = (ms: number) => act(async () => void jest.advanceTimersByTime(ms));

beforeEach(() => {
  jest.useFakeTimers();
  jest.clearAllMocks();
  PERMS.clear();
  ["read", "create", "update", "delete", "publish"].forEach((p) => PERMS.add(p));
  (api.fetchSiteState as jest.Mock).mockResolvedValue({ exists: true, site: { id: "s1", name: "Hilltop School" }, suggested_name: "" });
  (api.fetchPreview as jest.Mock).mockResolvedValue(PREVIEW);
  (api.fetchSources as jest.Mock).mockResolvedValue([]);
  (api.fetchFormOptions as jest.Mock).mockResolvedValue([]);
  (api.fetchPageOptions as jest.Mock).mockResolvedValue([]);
  listPageVersions.mockResolvedValue([]);
});

afterEach(() => {
  jest.useRealTimers();
});

describe("PageEditor", () => {
  it("shows the page as visitors will see it, with its status", async () => {
    await open();
    const preview = screen.getByTestId("page-preview");
    expect(within(preview).getByRole("heading", { name: "Welcome to Hilltop" })).toBeInTheDocument();
    expect(screen.getByText("Draft")).toBeInTheDocument();
    expect(screen.getByTestId("save-status")).toHaveTextContent("All changes saved");
    expect(heading().value).toBe("Welcome to Hilltop");
  });

  it("saves the draft a moment after the last change, from the copy it last got", async () => {
    savePageContent
      .mockResolvedValueOnce(page({ updated_at: "2026-12-01T10:05:00Z" }))
      .mockResolvedValueOnce(page({ updated_at: "2026-12-01T10:06:00Z" }));
    await open();

    fireEvent.change(heading(), { target: { value: "Welcome" } });
    expect(screen.getByTestId("save-status")).toHaveTextContent("Unsaved changes");
    expect(within(screen.getByTestId("page-preview")).getByRole("heading", { name: "Welcome" })).toBeInTheDocument();
    await wait(AUTOSAVE_MS - 100);
    expect(savePageContent).not.toHaveBeenCalled();

    await wait(200);
    await waitFor(() => expect(screen.getByTestId("save-status")).toHaveTextContent("All changes saved"));
    expect(savePageContent).toHaveBeenCalledTimes(1);
    const [id, content, base] = savePageContent.mock.calls[0];
    expect(id).toBe("pg1");
    expect(content[0].heading).toBe("Welcome");
    expect(base).toBe("2026-12-01T10:00:00Z");

    fireEvent.change(heading(), { target: { value: "Welcome back" } });
    await wait(AUTOSAVE_MS + 100);
    await waitFor(() => expect(savePageContent).toHaveBeenCalledTimes(2));
    expect(savePageContent.mock.calls[1][2]).toBe("2026-12-01T10:05:00Z");
  });

  it("does not send a draft with a block that would be refused, and says why Publish is off", async () => {
    await open(page({ draft_content: [HERO, VIDEO], block_count: 2 }));
    fireEvent.change(heading(), { target: { value: "New heading" } });
    await wait(AUTOSAVE_MS * 3);
    expect(savePageContent).not.toHaveBeenCalled();
    expect(screen.getByTestId("save-status")).toHaveTextContent("Not saved: fix the marked blocks");
    const publish = screen.getByRole("button", { name: "Publish" });
    expect(publish).toBeDisabled();
    expect(publish).toHaveAttribute("title", "Fix the block marked with a problem first.");
  });

  it("undoes and redoes a change", async () => {
    savePageContent.mockResolvedValue(page());
    await open();
    expect(screen.getByRole("button", { name: "Undo (Ctrl+Z)" })).toBeDisabled();
    fireEvent.change(heading(), { target: { value: "Changed" } });
    fireEvent.click(screen.getByRole("button", { name: "Undo (Ctrl+Z)" }));
    expect(heading().value).toBe("Welcome to Hilltop");
    fireEvent.click(screen.getByRole("button", { name: "Redo (Ctrl+Shift+Z)" }));
    expect(heading().value).toBe("Changed");
    fireEvent.keyDown(window, { key: "z", ctrlKey: true });
    expect(heading().value).toBe("Welcome to Hilltop");
  });

  it("saves unsaved changes before publishing", async () => {
    const order: string[] = [];
    savePageContent.mockImplementation(async () => {
      order.push("save");
      return page({ updated_at: "2026-12-01T10:05:00Z" });
    });
    publishPage.mockImplementation(async () => {
      order.push("publish");
      return page({ status: "published", has_unpublished_changes: false, version_count: 1, updated_at: "2026-12-01T10:06:00Z" });
    });
    await open();
    fireEvent.change(heading(), { target: { value: "Open day" } });
    fireEvent.click(screen.getByRole("button", { name: "Publish" }));

    await waitFor(() => expect(mockToast).toHaveBeenCalledWith("Page published"));
    expect(order).toEqual(["save", "publish"]);
    expect(screen.getByText("Published")).toBeInTheDocument();
    const again = screen.getByRole("button", { name: "Publish changes" });
    expect(again).toBeDisabled();
    expect(again).toHaveAttribute("title", "Nothing new to publish.");
  });

  it("does not publish when the save before it fails", async () => {
    savePageContent.mockRejectedValue(new ApiError("Heading must be 160 characters or fewer.", 422));
    await open();
    fireEvent.change(heading(), { target: { value: "Open day" } });
    fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The draft was not saved. Heading must be 160 characters or fewer.");
    expect(publishPage).not.toHaveBeenCalled();
    // The same refused content is not sent again by itself.
    await wait(AUTOSAVE_MS * 3);
    expect(savePageContent).toHaveBeenCalledTimes(1);
  });

  it("stops saving when someone else changed the page, and reloads their copy", async () => {
    savePageContent.mockRejectedValue(new ApiError("Someone else has changed this page since you opened it.", 409));
    await open();
    fireEvent.change(heading(), { target: { value: "Mine" } });
    await wait(AUTOSAVE_MS + 100);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Someone else has changed this page since you opened it.");
    await wait(AUTOSAVE_MS * 3);
    expect(savePageContent).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();

    fetchPage.mockResolvedValue(page({ draft_content: [{ ...HERO, heading: "Theirs" }], updated_at: "2026-12-01T11:00:00Z" }));
    fireEvent.click(within(alert).getByRole("button", { name: "Reload the page" }));
    await waitFor(() => expect(heading().value).toBe("Theirs"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("starts again from the published page after discarding changes", async () => {
    discardPageDraft.mockResolvedValue(page({ status: "published", has_unpublished_changes: false, version_count: 1, draft_content: [{ ...HERO, heading: "As published" }] }));
    await open(page({ status: "published", has_unpublished_changes: true, version_count: 1 }));
    fireEvent.click(screen.getByRole("button", { name: "Discard changes" }));
    const dialog = screen.getByRole("dialog", { name: "Discard changes?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Discard changes" }));
    await waitFor(() => expect(heading().value).toBe("As published"));
    expect(mockToast).toHaveBeenCalledWith("Changes discarded");
    expect(screen.getByRole("button", { name: "Undo (Ctrl+Z)" })).toBeDisabled();
  });

  it("lists versions and restores one as the draft after a confirmation", async () => {
    listPageVersions.mockResolvedValue([
      { id: "v2", number: 2, title: "Home", block_count: 3, published_by: { id: "u1", name: "Ama Mensah" }, created_at: "2026-12-01T09:00:00Z" },
      { id: "v1", number: 1, title: "Home", block_count: 1, published_by: null, created_at: "2026-11-01T09:00:00Z" },
    ]);
    restorePageVersion.mockResolvedValue(page({ status: "published", version_count: 2, draft_content: [{ ...HERO, heading: "From version 1" }] }));
    await open(page({ status: "published", has_unpublished_changes: false, version_count: 2 }));
    fireEvent.click(screen.getByRole("button", { name: "Versions (2)" }));
    expect(await screen.findByText("Version 2 (on the site now)")).toBeInTheDocument();
    expect(screen.getByText("dt:2026-12-01T09:00:00Z · Ama Mensah · 3 blocks")).toBeInTheDocument();
    expect(screen.getByText("dt:2026-11-01T09:00:00Z · 1 block")).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: "Restore" })[1]);
    expect(restorePageVersion).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", { name: "Restore version 1?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Restore" }));
    await waitFor(() => expect(heading().value).toBe("From version 1"));
    expect(restorePageVersion).toHaveBeenCalledWith("pg1", "v1");
    expect(mockToast).toHaveBeenCalledWith("Version 1 is now the draft");
  });

  it("lets a reader look without changing or publishing", async () => {
    PERMS.clear();
    PERMS.add("read");
    await open();
    expect(heading()).toBeDisabled();
    expect(screen.getByTestId("save-status")).toHaveTextContent("You can view this page but not change it");
    expect(screen.queryByRole("button", { name: "Undo (Ctrl+Z)" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    const publish = screen.getByRole("button", { name: "Publish" });
    expect(publish).toBeDisabled();
    expect(publish).toHaveAttribute("title", "Only a Website Manager can publish a page.");
  });

  it("says so when the page does not exist", async () => {
    fetchPage.mockRejectedValue(new ApiError("Not found", 404));
    render(<PageEditor />);
    expect(await screen.findByText(/doesn't exist or was deleted/)).toBeInTheDocument();
    expect(fetchPage).toHaveBeenCalledTimes(1);
  });
});
