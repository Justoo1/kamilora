/**
 * Menus (`/website/navigation`): each menu is checked as a whole before it
 * is saved (every problem listed at once), reordering changes the order that
 * is saved, only the header has sub-items, and what is sent is the shape the
 * API takes.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { MenusEditor } from "@/components/website/navigation/MenusEditor";
import {
  moveItem,
  placeServerErrors,
  toDrafts,
  toPayload,
  validateMenu,
} from "@/components/website/navigation/nav-model";
import { TOAST_EVENT } from "@/lib/toast";

let mockPermissions = ["read", "update"];

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website/navigation"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "editor@test.com",
        full_name: "Site Editor",
        is_admin: false,
        groups: [{ app_name: "website", permissions: mockPermissions }],
      },
      accessToken: "token",
    },
  }),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), post: jest.fn(), put: jest.fn(), patch: jest.fn(), delete: jest.fn() },
}));

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const put = apiClient.put as jest.Mock;

const site = { id: "site-1", name: "Hill School", is_published: false, publish_problems: [], maintenance_mode: false, primary_url: null };

const pages = [
  { id: "p-home", title: "Home", path: "/", is_public: true },
  { id: "p-about", title: "About us", path: "/about", is_public: true },
  { id: "p-fees", title: "Fees", path: "/fees", is_public: false },
];

const item = (over: Record<string, unknown>) => ({
  id: "n",
  label: "",
  page_id: null,
  page_title: null,
  page_is_public: true,
  url: null,
  href: "/",
  open_in_new_tab: false,
  children: [],
  ...over,
});

const nav = {
  header: [
    item({
      id: "n1",
      label: "Home",
      page_id: "p-home",
      page_title: "Home",
      children: [item({ id: "n1a", label: "Portal", url: "https://portal.example.org", open_in_new_tab: true })],
    }),
    item({ id: "n2", label: "About", page_id: "p-about", page_title: "About us" }),
  ],
  footer: [item({ id: "n3", label: "Contact", url: "/contact" })],
};

const header = () => within(screen.getByRole("region", { name: "Header menu" }));
const footer = () => within(screen.getByRole("region", { name: "Footer menu" }));

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "update"];
  get.mockImplementation((path: string) => {
    if (path === "/website/site") return Promise.resolve({ exists: true, site, suggested_name: "Hill School", base_domain: null });
    if (path === "/website/nav") return Promise.resolve(nav);
    if (path === "/website/pages/options") return Promise.resolve(pages);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
  put.mockImplementation(() => Promise.resolve(nav));
});

async function ready() {
  render(<MenusEditor />);
  await screen.findByRole("region", { name: "Header menu" });
  // The page picker's options have loaded.
  await screen.findByText("Home (/)");
}

it("lists every problem at once and saves nothing", async () => {
  await ready();
  fireEvent.click(header().getByRole("button", { name: "Add an item to the header" }));
  fireEvent.change(header().getByLabelText("Item 2 label"), { target: { value: "   " } });
  fireEvent.click(header().getByRole("button", { name: "Save header menu" }));

  const alert = await header().findByRole("alert");
  expect(within(alert).getByText(/these 3 problems/)).toBeInTheDocument();
  expect(within(alert).getByText("Item 2: Label is required.")).toBeInTheDocument();
  expect(within(alert).getByText("Item 3: Label is required.")).toBeInTheDocument();
  expect(within(alert).getByText("Item 3: Choose a page or type an address.")).toBeInTheDocument();
  expect(put).not.toHaveBeenCalled();

  // Fixing a field clears its message.
  fireEvent.change(header().getByLabelText("Item 2 label"), { target: { value: "About" } });
  expect(within(header().getByRole("alert")).queryByText("Item 2: Label is required.")).not.toBeInTheDocument();
});

it("refuses an address that isn't one", async () => {
  await ready();
  fireEvent.change(footer().getByLabelText("Item 1 address"), { target: { value: "example.org/contact" } });
  fireEvent.click(footer().getByRole("button", { name: "Save footer menu" }));
  expect(
    (await footer().findAllByText(/Address must start with \/, #, http:\/\/, https:\/\/, mailto: or tel:\./)).length,
  ).toBeGreaterThan(0);
  expect(put).not.toHaveBeenCalled();

  fireEvent.change(footer().getByLabelText("Item 1 address"), { target: { value: "" } });
  fireEvent.click(footer().getByRole("button", { name: "Save footer menu" }));
  expect((await footer().findAllByText(/Choose a page or type an address\./)).length).toBeGreaterThan(0);
  expect(put).not.toHaveBeenCalled();
});

it("saves the order after a move", async () => {
  await ready();
  fireEvent.click(header().getByRole("button", { name: "Move Item 1 down" }));
  expect(header().getByLabelText("Item 1 label")).toHaveValue("About");
  fireEvent.click(header().getByRole("button", { name: "Save header menu" }));

  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  const [path, body] = put.mock.calls[0];
  expect(path).toBe("/website/nav/header");
  expect(body.items.map((i: { label: string }) => i.label)).toEqual(["About", "Home"]);
});

it("sends the whole menu in the shape the API takes, and says Saved", async () => {
  const toasts: string[] = [];
  const onToast = (e: Event) => toasts.push((e as CustomEvent).detail.message);
  window.addEventListener(TOAST_EVENT, onToast);
  await ready();

  const save = header().getByRole("button", { name: "Save header menu" });
  expect(save).toBeDisabled();
  expect(save).toHaveAttribute("title", "Nothing has changed yet");

  fireEvent.change(header().getByLabelText("Item 2 label"), { target: { value: "  About the school " } });
  fireEvent.change(header().getByLabelText("Item 2 goes to"), { target: { value: "url" } });
  fireEvent.change(header().getByLabelText("Item 2 address"), { target: { value: " /about-us " } });
  fireEvent.click(header().getByLabelText("Item 2: open in a new tab"));
  expect(save).toBeEnabled();
  fireEvent.click(save);

  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put).toHaveBeenCalledWith("/website/nav/header", {
    items: [
      {
        label: "Home",
        page_id: "p-home",
        url: null,
        open_in_new_tab: false,
        children: [
          { label: "Portal", page_id: null, url: "https://portal.example.org", open_in_new_tab: true, children: [] },
        ],
      },
      { label: "About the school", page_id: null, url: "/about-us", open_in_new_tab: true, children: [] },
    ],
  });
  await waitFor(() => expect(toasts).toContain("Saved"));
  window.removeEventListener(TOAST_EVENT, onToast);
});

it("offers sub-items in the header only", async () => {
  await ready();
  expect(header().getByRole("button", { name: "Add a sub-item to Item 1" })).toBeInTheDocument();
  expect(header().getByLabelText("Item 1, sub-item 1 label")).toHaveValue("Portal");
  expect(footer().queryByRole("button", { name: /Add a sub-item/ })).not.toBeInTheDocument();

  fireEvent.click(header().getByRole("button", { name: "Add a sub-item to Item 2" }));
  expect(header().getByLabelText("Item 2, sub-item 1 label")).toHaveValue("");
});

it("stops at twelve sub-items, with the reason", async () => {
  await ready();
  const add = () => header().getByRole("button", { name: "Add a sub-item to Item 2" });
  for (let i = 0; i < 12; i += 1) fireEvent.click(add());
  expect(add()).toBeDisabled();
  expect(add()).toHaveAttribute("title", "An item can have up to 12 sub-items");
});

it("limits what can be typed to the column lengths", async () => {
  await ready();
  expect(header().getByLabelText("Item 1 label")).toHaveAttribute("maxLength", "60");
  expect(footer().getByLabelText("Item 1 address")).toHaveAttribute("maxLength", "500");
});

it("notes an item whose page visitors can't see yet", async () => {
  get.mockImplementation((path: string) => {
    if (path === "/website/site") return Promise.resolve({ exists: true, site, suggested_name: "Hill School", base_domain: null });
    if (path === "/website/nav") {
      return Promise.resolve({ header: [item({ id: "n9", label: "Fees", page_id: "p-fees", page_title: "Fees", page_is_public: false })], footer: [] });
    }
    if (path === "/website/pages/options") return Promise.resolve(pages);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
  render(<MenusEditor />);
  expect(await screen.findByText("Fees (/fees), not public yet")).toBeInTheDocument();
  expect(screen.getByText("Visitors won't see this item until the page is published.")).toBeInTheDocument();
  expect(screen.getByText(/This menu has 0 items/)).toBeInTheDocument();
});

it("puts the API's field errors on the rows they are about", async () => {
  const { ApiError } = jest.requireActual("@/lib/api-client");
  put.mockRejectedValue(
    new ApiError("Invalid", 422, null, {
      fields: { "items.0.url": "Choose a page or type an address, not both.", items: "A page in this menu no longer exists." },
    }),
  );
  await ready();
  fireEvent.change(footer().getByLabelText("Item 1 label"), { target: { value: "Get in touch" } });
  fireEvent.click(footer().getByRole("button", { name: "Save footer menu" }));
  expect(await footer().findByText("Choose a page or type an address, not both.")).toBeInTheDocument();
  expect(footer().getByText("A page in this menu no longer exists.")).toBeInTheDocument();
});

it("removes an item with sub-items only after asking", async () => {
  await ready();
  fireEvent.click(header().getByRole("button", { name: "Remove Item 1" }));
  expect(await screen.findByText("Remove Item 1?")).toBeInTheDocument();
  expect(header().getByLabelText("Item 1 label")).toHaveValue("Home");
  fireEvent.click(screen.getByRole("button", { name: "Remove" }));
  expect(header().getByLabelText("Item 1 label")).toHaveValue("About");
});

it("is read-only for someone who may not update", async () => {
  mockPermissions = ["read"];
  await ready();
  expect(screen.getByText("You can view the menus but not change them.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Save/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Add/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Move/ })).not.toBeInTheDocument();
  expect(header().getByLabelText("Item 1 label")).toBeDisabled();
});

describe("the rules", () => {
  it("flattens the footer and trims what is sent", () => {
    const drafts = toDrafts(nav.header as never);
    drafts[0].label = "  Home  ";
    expect(toPayload(drafts, "footer")[0]).toEqual({
      label: "Home",
      page_id: "p-home",
      url: null,
      open_in_new_tab: false,
      children: [],
    });
    expect(toPayload(drafts, "header")[0].children).toHaveLength(1);
  });

  it("names a page that no longer exists, and an address with spaces or two slashes", () => {
    const drafts = toDrafts([
      item({ label: "Gone", page_id: "p-deleted" }),
      item({ label: "Spaces", url: "/about us" }),
      item({ label: "Slashes", url: "//evil.example.org" }),
      item({ label: "Mail", url: "mailto:office@example.org" }),
    ] as never);
    const found = validateMenu(drafts, "footer", pages);
    expect(found.map((p) => `${p.where}: ${p.message}`)).toEqual([
      "Item 1: This page no longer exists. Choose another.",
      "Item 2: Address must start with /, #, http://, https://, mailto: or tel:.",
      "Item 3: Address must start with /, #, http://, https://, mailto: or tel:.",
    ]);
  });

  it("maps the API's paths onto rows", () => {
    const drafts = toDrafts(nav.header as never);
    const { byField, rest } = placeServerErrors(
      { "items.0.children.0.label": "Label is required.", "items.1.url": "Bad.", items: "Whole menu." },
      drafts,
    );
    expect(byField).toEqual({
      [`${drafts[0].children[0].key}.label`]: "Label is required.",
      [`${drafts[1].key}.target`]: "Bad.",
    });
    expect(rest).toEqual(["Whole menu."]);
  });

  it("moves within bounds only", () => {
    expect(moveItem(["a", "b", "c"], 0, 2)).toEqual(["b", "c", "a"]);
    const list = ["a", "b"];
    expect(moveItem(list, 0, -1)).toBe(list);
  });
});
