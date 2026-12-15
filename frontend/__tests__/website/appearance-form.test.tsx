/**
 * Website → Appearance: unreadable text and bad hex values never reach the
 * API, only what changed is sent, and the preview follows the colours being
 * edited before they are saved.
 */

import { createEvent, fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AppearanceForm } from "@/components/website/settings/AppearanceForm";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website/appearance"),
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

const get = apiClient.get as jest.Mock;
const patch = apiClient.patch as jest.Mock;

const theme = {
  primary: "#1d4ed8",
  accent: "#f59e0b",
  background: "#ffffff",
  text: "#111827",
  fonts: "modern",
  buttons: "rounded",
  header: "standard",
};

const noContact = { address: null, phone: null, email: null, hours: null };

const site = {
  id: "site-1",
  name: "St Mary's School",
  tagline: "Learning for life",
  is_published: false,
  published_at: null,
  theme,
  logo: null,
  favicon: null,
  company_logo_url: "/uploads/company/logo.png",
  contact: noContact,
  company_contact: noContact,
  social: {},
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

const preview = {
  site: {
    name: site.name,
    tagline: site.tagline,
    primary_host: "stmarys.example.org",
    theme,
    on_primary: "#ffffff",
    on_accent: "#000000",
    logo: null,
    logo_url: null,
    favicon_url: null,
    contact: noContact,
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
    header_nav: [{ label: "About us", href: "/about", open_in_new_tab: false, children: [] }],
    footer_nav: [],
    has_news: false,
    has_events: false,
    time_zone: "UTC",
    turnstile_site_key: null,
  },
  news: [],
  events: [],
  forms: {},
  sources: {},
};

const LOW_CONTRAST =
  "Text colour is too close to the background to read. Choose a darker text or a lighter background.";

const save = () => fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const frame = () => screen.getByTestId("site-preview").querySelector(".ws-site") as HTMLElement;

beforeEach(() => {
  jest.clearAllMocks();
  get.mockImplementation((path: string) => {
    if (path === "/website/site") {
      return Promise.resolve({ exists: true, site, suggested_name: site.name, base_domain: null });
    }
    if (path === "/website/preview") return Promise.resolve(preview);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

async function open() {
  render(<AppearanceForm />);
  await screen.findByLabelText("Primary colour");
  await screen.findByTestId("site-preview");
}

it("keeps Save off until something changes", async () => {
  await open();
  expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  type("Accent colour", "#00aa88");
  expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
});

it("refuses text that can't be read on the background, with the server's words", async () => {
  await open();
  type("Text colour", "#eeeeee");
  // Said as soon as the colours clash, before any save.
  expect(screen.getByText(LOW_CONTRAST)).toBeInTheDocument();
  expect(screen.getByText(/needs at least 4.5/)).toBeInTheDocument();

  save();
  expect(await screen.findByText(LOW_CONTRAST)).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();

  // Fixing either colour clears it.
  type("Background colour", "#000000");
  expect(screen.queryByText(LOW_CONTRAST)).not.toBeInTheDocument();
});

it("refuses a colour that isn't a six-digit hex value", async () => {
  await open();
  type("Primary colour", "#12");
  type("Accent colour", "orange");
  save();
  expect(await screen.findByText("Primary colour must be a six-digit hex value such as #1d4ed8.")).toBeInTheDocument();
  expect(screen.getByText("Accent colour must be a six-digit hex value such as #1d4ed8.")).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
});

it("warns, without blocking, when links would be hard to read", async () => {
  patch.mockResolvedValue({ ...site, theme: { ...theme, primary: "#f59e0b" } });
  await open();
  type("Primary colour", "#F59E0B");
  expect(screen.getByText(/Links use the primary colour/)).toBeInTheDocument();
  save();
  await waitFor(() =>
    expect(patch).toHaveBeenCalledWith("/website/site", { theme: { ...theme, primary: "#f59e0b" } }),
  );
});

it("sends only what changed", async () => {
  patch.mockResolvedValue({ ...site, theme: { ...theme, fonts: "classic" } });
  await open();
  fireEvent.click(screen.getByRole("radio", { name: /Classic/ }));
  save();
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  // The theme is stored whole; the logo and icon were not touched, so they are not sent.
  expect(patch).toHaveBeenCalledWith("/website/site", { theme: { ...theme, fonts: "classic" } });
  await waitFor(() => expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled());
});

it("keeps the colour picker and the hex box in step", async () => {
  await open();
  fireEvent.change(screen.getByLabelText("Pick the primary colour"), { target: { value: "#aa0000" } });
  expect(screen.getByLabelText("Primary colour")).toHaveValue("#aa0000");
  type("Primary colour", "#00aa00");
  expect(screen.getByLabelText("Pick the primary colour")).toHaveValue("#00aa00");
});

it("draws the preview from the theme being edited, before saving", async () => {
  await open();
  expect(frame().style.getPropertyValue("--ws-bg")).toBe("#ffffff");
  expect(within(screen.getByTestId("site-preview")).getAllByText("About us").length).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole("button", { name: /Night/ }));
  expect(frame().style.getPropertyValue("--ws-bg")).toBe("#0f172a");
  expect(frame().style.getPropertyValue("--ws-primary")).toBe("#38bdf8");
  expect(frame().style.getPropertyValue("--ws-on-primary")).toBe("#000000");

  fireEvent.click(screen.getByRole("radio", { name: /Pill/ }));
  fireEvent.click(screen.getByRole("radio", { name: /Elegant/ }));
  fireEvent.click(screen.getByRole("radio", { name: "Logo and a menu button" }));
  expect(frame()).toHaveAttribute("data-buttons", "pill");
  expect(frame()).toHaveAttribute("data-fonts", "elegant");
  expect(frame().querySelector(".ws-header")).toHaveAttribute("data-style", "minimal");
  expect(patch).not.toHaveBeenCalled();
});

it("sets the preview to phone and tablet widths", async () => {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Phone" }));
  expect(screen.getByTestId("site-preview").style.width).toBe("390px");
  fireEvent.click(screen.getByRole("button", { name: "Tablet" }));
  expect(screen.getByTestId("site-preview").style.width).toBe("768px");
});

it("doesn't follow links inside the preview", async () => {
  await open();
  const link = within(screen.getByTestId("site-preview")).getAllByText("About us")[0];
  const click = createEvent.click(link);
  fireEvent(link, click);
  expect(click.defaultPrevented).toBe(true);
});

it("says the company's logo is used while none is chosen", async () => {
  await open();
  expect(screen.getByText("No logo chosen: your company's own logo is used.")).toBeInTheDocument();
  expect(screen.getByAltText("Your company's logo")).toHaveAttribute(
    "src",
    expect.stringContaining("/uploads/company/logo.png"),
  );
});

it("shows the API's message under the colour it names", async () => {
  patch.mockRejectedValue(
    new ApiError("Text colour is refused.", 422, null, { fields: { "theme.text": "Text colour is refused." } }),
  );
  await open();
  type("Text colour", "#222222");
  save();
  expect(await screen.findByText("Text colour is refused.")).toBeInTheDocument();
  type("Text colour", "#333333");
  expect(screen.queryByText("Text colour is refused.")).not.toBeInTheDocument();
});

it("resets to the saved values", async () => {
  await open();
  type("Primary colour", "#aa0000");
  fireEvent.click(screen.getByRole("button", { name: "Reset" }));
  fireEvent.click(await screen.findByRole("button", { name: "Leave" }));
  expect(screen.getByLabelText("Primary colour")).toHaveValue("#1d4ed8");
  expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
});
