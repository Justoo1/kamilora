/**
 * Website → Site settings: every client-side problem is listed at once, the
 * API's messages land under their fields, and only what changed is sent.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { SiteSettingsForm } from "@/components/website/settings/SiteSettingsForm";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website/settings"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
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

jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: ({ resModel, resId, title }: { resModel: string; resId: string; title: string }) => (
    <div data-testid="history">{`${title} ${resModel} ${resId}`}</div>
  ),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    put: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
    postForm: jest.fn(),
  },
}));

import { ApiError, apiClient } from "@/lib/api-client";
import { TOAST_EVENT } from "@/lib/toast";

const get = apiClient.get as jest.Mock;
const patch = apiClient.patch as jest.Mock;

const site = {
  id: "site-1",
  name: "St Mary's School",
  tagline: "Learning for life",
  is_published: true,
  published_at: "2026-01-01T00:00:00Z",
  theme: {
    primary: "#1d4ed8",
    accent: "#f59e0b",
    background: "#ffffff",
    text: "#111827",
    fonts: "modern",
    buttons: "rounded",
    header: "standard",
  },
  logo: null,
  favicon: null,
  company_logo_url: null,
  contact: { address: null, phone: "030 000 0000", email: null, hours: null },
  company_contact: { address: "1 School Road, Accra", phone: "030 111 1111", email: "office@stmarys.test", hours: null },
  social: { facebook: "https://facebook.com/stmarys" },
  footer_text: null,
  seo_title: null,
  seo_description: null,
  share_image: null,
  verification_tag: null,
  announcement_active: false,
  announcement_text: null,
  announcement_link: null,
  maintenance_mode: false,
  maintenance_message: null,
  submission_retention_days: null,
  primary_url: "https://stmarys.example.org",
  publish_problems: [],
};

const saveButton = () => screen.getByRole("button", { name: "Save changes" });
const save = () => fireEvent.click(saveButton());
const type = (label: string | RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => {
  jest.clearAllMocks();
  get.mockImplementation((path: string) => {
    if (path === "/website/site") {
      return Promise.resolve({ exists: true, site, suggested_name: site.name, base_domain: null });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

async function open() {
  render(<SiteSettingsForm />);
  await screen.findByLabelText(/^Site name/);
}

it("shows the site's history under the settings", async () => {
  await open();
  expect(screen.getByTestId("history")).toHaveTextContent("Site history web_sites site-1");
});

it("keeps Save off until something changes", async () => {
  await open();
  expect(saveButton()).toBeDisabled();
  type("Tagline", "A new line");
  expect(saveButton()).toBeEnabled();
  type("Tagline", "Learning for life");
  expect(saveButton()).toBeDisabled();
});

it("lists every problem at once and sends nothing", async () => {
  await open();
  type(/^Site name/, "   ");
  fireEvent.click(screen.getByLabelText("Show an announcement bar"));
  type("Announcement link", "www.example.org");
  type("Instagram", "instagram.com/stmarys");
  type("Email", "not-an-email");
  type("Search console verification code", '<meta content="abc">');
  type("Days to keep messages", "0");
  save();

  const messages = [
    "Site name is required.",
    "Announcement text is required while the bar is on.",
    "Announcement link must start with /, #, http://, https://, mailto: or tel:.",
    "Instagram link must start with http:// or https://.",
    "Email must be a valid email address, such as office@example.org.",
    "Verification code can only have letters, digits and - _ = .",
    "Days to keep messages must be a whole number from 1 to 3650.",
  ];
  // Each one above the form and under its own field.
  for (const message of messages) expect(await screen.findAllByText(message)).toHaveLength(2);
  expect(screen.getByText("Fix these before saving:")).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();

  // Changing a field clears its message.
  type(/^Site name/, "St Mary's");
  expect(screen.queryByText("Site name is required.")).not.toBeInTheDocument();
});

it.each(["3651", "abc", "1.5", "-3"])("refuses %s as the days to keep messages", async (value) => {
  await open();
  type("Days to keep messages", value);
  save();
  expect(
    (await screen.findAllByText("Days to keep messages must be a whole number from 1 to 3650.")).length,
  ).toBeGreaterThan(0);
  expect(screen.getByLabelText("Days to keep messages")).toHaveValue(value);
  expect(patch).not.toHaveBeenCalled();
});

it("sends only the fields that changed, trimmed", async () => {
  patch.mockResolvedValue({ ...site, tagline: "Since 1950", submission_retention_days: 365 });
  const toasts: string[] = [];
  const onToast = (e: Event) => toasts.push((e as CustomEvent).detail.message);
  window.addEventListener(TOAST_EVENT, onToast);

  await open();
  type("Tagline", "  Since 1950  ");
  type("Days to keep messages", "365");
  save();
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(patch).toHaveBeenCalledWith("/website/site", { tagline: "Since 1950", submission_retention_days: 365 });
  await waitFor(() => expect(toasts).toContain("Saved"));
  expect(saveButton()).toBeDisabled();
  window.removeEventListener(TOAST_EVENT, onToast);
});

it("sends contact details and social links whole, blanks left out", async () => {
  patch.mockResolvedValue(site);
  await open();
  type("Phone", "");
  type("Facebook", "");
  type("YouTube", "https://youtube.com/@stmarys");
  save();
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(patch).toHaveBeenCalledWith("/website/site", {
    contact: { address: null, phone: null, email: null, hours: null },
    social: { youtube: "https://youtube.com/@stmarys" },
  });
});

it("clears a setting by sending null", async () => {
  patch.mockResolvedValue({ ...site, tagline: null });
  await open();
  type("Tagline", "  ");
  save();
  await waitFor(() => expect(patch).toHaveBeenCalledWith("/website/site", { tagline: null }));
});

it("shows the company's details where a contact field is blank", async () => {
  await open();
  expect(screen.getByLabelText("Address")).toHaveAttribute("placeholder", "1 School Road, Accra");
  expect(screen.getByLabelText("Email")).toHaveAttribute("placeholder", "office@stmarys.test");
  expect(screen.getAllByText("Blank uses your company details.").length).toBeGreaterThan(0);
});

it("shows the API's messages under their fields", async () => {
  patch.mockRejectedValue(
    new ApiError("Invalid.", 422, null, {
      fields: {
        "contact.email": "Email is not a valid email address.",
        seo_title: "Title must be 70 characters or fewer.",
        announcement_text: "Announcement text is required while the bar is on.",
      },
    }),
  );
  await open();
  type("Email", "office@stmarys.example");
  save();
  expect(await screen.findByText("Email is not a valid email address.")).toBeInTheDocument();
  expect(screen.getByText("Title must be 70 characters or fewer.")).toBeInTheDocument();
  expect(screen.getByText("Announcement text is required while the bar is on.")).toBeInTheDocument();

  type("Email", "office@stmarys.test");
  expect(screen.queryByText("Email is not a valid email address.")).not.toBeInTheDocument();
});

it("shows an error no field owns above the form", async () => {
  patch.mockRejectedValue(new ApiError("This company has no website.", 409));
  await open();
  type("Tagline", "Another");
  save();
  expect(await screen.findByText("This company has no website.")).toBeInTheDocument();
});

it("warns what maintenance mode does while it is on", async () => {
  await open();
  expect(screen.queryByText(/visitors see only the message below/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("Put the site in maintenance mode"));
  expect(screen.getByText(/visitors see only the message below/)).toBeInTheDocument();
});

it("counts the search title and previews the search result", async () => {
  await open();
  const result = screen.getByTestId("search-preview");
  expect(result).toHaveTextContent("https://stmarys.example.org");
  expect(result).toHaveTextContent("St Mary's School");
  expect(result).toHaveTextContent("Learning for life");

  type("Title in search results", "St Mary's School, Accra");
  type("Description in search results", "A day school for ages 4 to 15.");
  expect(screen.getByText("23 / 70")).toBeInTheDocument();
  expect(screen.getByText("30 / 200")).toBeInTheDocument();
  expect(result).toHaveTextContent("St Mary's School, Accra");
  expect(result).toHaveTextContent("A day school for ages 4 to 15.");
  expect(screen.getByLabelText("Title in search results")).toHaveAttribute("maxLength", "70");
});

it("discards changes back to the saved values", async () => {
  await open();
  type("Tagline", "Something else");
  fireEvent.click(screen.getByRole("button", { name: "Discard" }));
  fireEvent.click(await screen.findByRole("button", { name: "Leave" }));
  expect(screen.getByLabelText("Tagline")).toHaveValue("Learning for life");
});
