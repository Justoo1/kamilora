/**
 * One announcement (`/school/portal/announcements/[id]` and `/new`): every
 * missing field said at once, publishing only once saved and with what will
 * happen spelled out, withdrawing only with a reason, and a published
 * announcement editable only to pin it.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AnnouncementPage, NewAnnouncementPage } from "@/components/portal/AnnouncementPage";
import * as api from "@/lib/portal";
import type { Announcement } from "@/lib/portal";
import * as school from "@/lib/school";
import { toast } from "@/lib/toast";

const PERMS = new Set<string>();
const push = jest.fn();
let mockId = "a1";

jest.mock("@/lib/portal", () => ({
  ...jest.requireActual("@/lib/portal"),
  fetchAnnouncement: jest.fn(),
  createAnnouncement: jest.fn(),
  updateAnnouncement: jest.fn(),
  publishAnnouncement: jest.fn(),
  withdrawAnnouncement: jest.fn(),
  announcementToDraft: jest.fn(),
}));
jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchGradeLevels: jest.fn(),
  fetchAcademicYears: jest.fn(),
  fetchClassOptions: jest.fn(),
  refreshChatter: jest.fn(),
}));
jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => <div>History panel</div> }));
jest.mock("@/components/shared/RichTextEditor", () => ({
  RichTextEditor: ({ value, onChange, readOnly, ariaLabel }: { value: string; onChange: (v: string) => void; readOnly?: boolean; ariaLabel?: string }) => (
    <textarea aria-label={ariaLabel} value={value} readOnly={readOnly} onChange={(e) => onChange(e.target.value)} />
  ),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({ id: mockId }),
  usePathname: () => "/school/portal/announcements/a1",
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

const fetchAnnouncement = api.fetchAnnouncement as jest.Mock;

function announcement(overrides: Partial<Announcement>): Announcement {
  return {
    id: "a1",
    title: "Sports day",
    status: "draft",
    audience: "school",
    audience_text: "Whole school",
    for_guardians: true,
    for_students: false,
    pinned: false,
    author: { id: "u9", name: "Head Teacher" },
    published_at: null,
    emailed_at: null,
    emailed_count: null,
    created_at: "2026-12-01T09:00:00Z",
    updated_at: "2026-12-01T09:00:00Z",
    body: "<p>Friday at 9.</p>",
    grade_levels: [],
    classes: [],
    published_by: null,
    withdrawn_at: null,
    withdrawn_reason: null,
    reach_students: 120,
    reach_emails: 95,
    email_on: true,
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  mockId = "a1";
  PERMS.clear();
  ["read", "create", "update", "delete", "manage", "publish"].forEach((p) => PERMS.add(p));
  (school.fetchGradeLevels as jest.Mock).mockResolvedValue([]);
  (school.fetchAcademicYears as jest.Mock).mockResolvedValue([]);
  (school.fetchClassOptions as jest.Mock).mockResolvedValue([]);
});

it("lists every missing field at once on a new announcement", async () => {
  render(<NewAnnouncementPage />);
  fireEvent.click(screen.getByRole("checkbox", { name: "Guardians" }));
  fireEvent.click(screen.getByRole("radio", { name: "Classes" }));
  fireEvent.change(screen.getByLabelText("Message"), { target: { value: "<p>Hi</p>" } });
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  expect(screen.getByText("Title is required.")).toBeInTheDocument();
  expect(screen.getByText("Choose who it is for: guardians, students or both.")).toBeInTheDocument();
  expect(screen.getByText("Choose at least one class.")).toBeInTheDocument();
  expect(api.createAnnouncement).not.toHaveBeenCalled();
});

it("does not count the editor's empty paragraph as a change", async () => {
  render(<NewAnnouncementPage />);
  const save = screen.getByRole("button", { name: "Save draft" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Message"), { target: { value: "<p></p>" } });
  expect(save).toBeDisabled();
  expect(save).toHaveAttribute("title", "Nothing has been written yet");
});

it("saves a new announcement as a draft and opens it", async () => {
  (api.createAnnouncement as jest.Mock).mockResolvedValue(announcement({ id: "a7" }));
  render(<NewAnnouncementPage />);
  fireEvent.change(screen.getByRole("textbox", { name: /^Title/ }), { target: { value: "  Sports day " } });
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  await waitFor(() =>
    expect(api.createAnnouncement).toHaveBeenCalledWith(
      expect.objectContaining({ title: "Sports day", audience: "school", grade_level_ids: [], class_ids: [] }),
    ),
  );
  expect(toast).toHaveBeenCalledWith("Announcement saved as a draft");
  expect(push).toHaveBeenCalledWith("/school/portal/announcements/a7");
});

it("publishes a saved draft after saying who sees it and who is emailed", async () => {
  fetchAnnouncement.mockResolvedValue(announcement({}));
  (api.publishAnnouncement as jest.Mock).mockResolvedValue(announcement({ status: "published" }));
  render(<AnnouncementPage />);
  await screen.findByText("History panel");

  // Not while there are unsaved changes.
  fireEvent.change(screen.getByRole("textbox", { name: /^Title/ }), { target: { value: "Sports day!" } });
  expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: /^Title/ }), { target: { value: "Sports day" } });

  fireEvent.click(screen.getByRole("button", { name: "Publish" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText(/families of 120 students/)).toBeInTheDocument();
  expect(within(dialog).getByText(/emailed once, to 95 addresses/)).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Publish" }));
  await waitFor(() => expect(api.publishAnnouncement).toHaveBeenCalledWith("a1"));
  expect(toast).toHaveBeenCalledWith("Published");
});

it("says the email is off when the school has switched it off", async () => {
  fetchAnnouncement.mockResolvedValue(announcement({ email_on: false }));
  render(<AnnouncementPage />);
  await screen.findByText("History panel");
  fireEvent.click(screen.getByRole("button", { name: "Publish" }));
  expect(within(screen.getByRole("dialog")).getByText(/shown on the portal only/)).toBeInTheDocument();
});

it("allows only the pin on a published announcement and withdraws it with a reason", async () => {
  fetchAnnouncement.mockResolvedValue(
    announcement({ status: "published", published_at: "2026-12-02T09:00:00Z", emailed_at: "2026-12-02T09:01:00Z", emailed_count: 95 }),
  );
  (api.withdrawAnnouncement as jest.Mock).mockResolvedValue(announcement({ status: "withdrawn", withdrawn_reason: "Wrong date" }));
  render(<AnnouncementPage />);
  await screen.findByText("History panel");
  expect(screen.getByRole("textbox", { name: /^Title/ })).toBeDisabled();
  expect(screen.getByRole("checkbox", { name: "Guardians" })).toBeDisabled();
  expect(screen.getByRole("checkbox", { name: "Pin to the top" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Publish" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Withdraw" }));
  const dialog = screen.getByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Withdraw" }));
  expect(within(dialog).getByText("Reason is required.")).toBeInTheDocument();
  expect(api.withdrawAnnouncement).not.toHaveBeenCalled();
  fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: " Wrong date " } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Withdraw" }));
  await waitFor(() => expect(api.withdrawAnnouncement).toHaveBeenCalledWith("a1", "Wrong date"));
});

it("leaves a published announcement read-only to someone without publish", async () => {
  PERMS.delete("publish");
  fetchAnnouncement.mockResolvedValue(announcement({ status: "published" }));
  render(<AnnouncementPage />);
  await screen.findByText("History panel");
  expect(screen.getByRole("checkbox", { name: "Pin to the top" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Withdraw" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
});

it("shows the not-found page for an announcement that is gone", async () => {
  const { ApiError } = jest.requireActual("@/lib/api-client");
  fetchAnnouncement.mockRejectedValue(new ApiError("Not found", 404, "not_found"));
  render(<AnnouncementPage />);
  const back = await screen.findByRole("link", { name: /Announcements/ });
  expect(back).toHaveAttribute("href", "/school/portal/announcements");
  expect(screen.queryByText("History panel")).not.toBeInTheDocument();
});
