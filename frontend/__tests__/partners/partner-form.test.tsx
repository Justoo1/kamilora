import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { PartnerFormContent } from "@/app/(dashboard)/partners/components/PartnerFormContent";

/**
 * Three defects on the partner create/edit form.
 *
 * NAP-197 — inline tag creation. Creating a tag is governed by `partner_tags`,
 * attaching one by `partners: update`, so a Contact Admin with only Partner Tag
 * User may pick from the list but not add to it. The mutation's onError used to
 * treat every failure as the 409 "already exists" race and return silently,
 * which turned a 403 into a button that did nothing at all.
 *
 * NAP-201 — the Linked User picker read /users/all, gated on the `users` app,
 * which a Contact Admin does not hold. It now reads /users/directory.
 *
 * NAP-198 — the "days" suffix. jsdom computes no layout, so the class is the
 * only observable: the suffix is positioned against the relative wrapper, and
 * the input has to fill that wrapper or the two drift apart. Asserting `w-full`
 * is asserting the fix, not the symptom, and it is the assertion that fails if
 * someone drops it again.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/partners/new"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() })),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: { get: jest.fn(), post: jest.fn(), put: jest.fn(), delete: jest.fn() },
}));

jest.mock("@/lib/products", () => ({
  fetchPricelists: jest.fn(async () => ({ items: [] })),
  pricelistDisplayName: (p: { name: string }) => p.name,
}));

jest.mock("@/lib/partners", () => {
  const actual = jest.requireActual("@/lib/partners");
  return {
    ...actual,
    getTags: jest.fn(),
    createTag: jest.fn(),
    getPartners: jest.fn(async () => ({ items: [] })),
    getPartner: jest.fn(),
    createPartner: jest.fn(),
    updatePartner: jest.fn(),
    setPartnerTags: jest.fn(),
  };
});

import { apiClient } from "@/lib/api-client";
import { getTags, createTag } from "@/lib/partners";

const EXISTING_TAG = { id: "t1", name: "Key Account", color: "#22c55e" };

const withGroups = (groups: { app_name: string; permissions: string[] }[]) => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: false, groups },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

const CONTACT_ADMIN = {
  app_name: "partners",
  permissions: ["read", "create", "update", "delete"],
};
const TAG_USER = { app_name: "partner_tags", permissions: ["read"] };
const TAG_ADMIN = {
  app_name: "partner_tags",
  permissions: ["read", "create", "update", "delete"],
};

beforeEach(() => {
  jest.clearAllMocks();
  (getTags as jest.Mock).mockResolvedValue([EXISTING_TAG]);
  (apiClient.get as jest.Mock).mockResolvedValue([
    { id: "u1", email: "someone@example.com", full_name: "Someone" },
  ]);
});

async function typeInTagBox(value: string) {
  const box = await screen.findByPlaceholderText(/Search or create a tag/i);
  fireEvent.focus(box);
  fireEvent.change(box, { target: { value } });
  return box;
}

describe("Inline tag creation", () => {
  it("tells a Contact Admin with only Tag User that they cannot create tags", async () => {
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN, TAG_USER]));
    render(<PartnerFormContent mode="create" />);

    await typeInTagBox("Brand New Tag");

    expect(
      await screen.findByText(/do not have permission to create tags/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Create “Brand New Tag”/i }),
    ).not.toBeInTheDocument();
    expect(createTag).not.toHaveBeenCalled();
  });

  it("still lets that role attach an existing tag", async () => {
    // Assignment goes through `partners: update`, not `partner_tags`, so
    // withdrawing the create affordance must not disable search and select.
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN, TAG_USER]));
    render(<PartnerFormContent mode="create" />);

    await typeInTagBox("Key");
    const option = await screen.findByRole("button", { name: /Key Account/i });
    fireEvent.mouseDown(option);

    expect(
      await screen.findByRole("button", { name: /Remove Key Account/i }),
    ).toBeInTheDocument();
  });

  it("offers Create to a role that holds partner_tags create", async () => {
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN, TAG_ADMIN]));
    render(<PartnerFormContent mode="create" />);

    await typeInTagBox("Brand New Tag");

    expect(
      await screen.findByRole("button", { name: /Create/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/do not have permission to create tags/i),
    ).not.toBeInTheDocument();
  });

  it("surfaces a create failure instead of doing nothing", async () => {
    (createTag as jest.Mock).mockRejectedValue(new Error("Tag limit reached"));
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN, TAG_ADMIN]));
    render(<PartnerFormContent mode="create" />);

    await typeInTagBox("Brand New Tag");
    fireEvent.mouseDown(await screen.findByRole("button", { name: /Create/i }));

    expect(await screen.findByText(/Tag limit reached/i)).toBeInTheDocument();
  });

  it("still recovers from the 409 race by attaching the tag someone else made", async () => {
    // The one failure the old handler was written for, and the reason it cannot
    // simply be replaced with an error message.
    (createTag as jest.Mock).mockRejectedValue(new Error("already exists"));
    (getTags as jest.Mock)
      .mockResolvedValueOnce([])
      .mockResolvedValue([{ id: "t9", name: "Raced Tag", color: null }]);
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN, TAG_ADMIN]));
    render(<PartnerFormContent mode="create" />);

    await typeInTagBox("Raced Tag");
    fireEvent.mouseDown(await screen.findByRole("button", { name: /Create/i }));

    expect(
      await screen.findByRole("button", { name: /Remove Raced Tag/i }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/already exists/i)).not.toBeInTheDocument();
  });
});

describe("Linked User picker", () => {
  it("reads the tenant directory, not the admin user list", async () => {
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN, TAG_ADMIN]));
    render(<PartnerFormContent mode="create" />);

    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    const paths = (apiClient.get as jest.Mock).mock.calls.map((c) => c[0]);
    expect(paths).toContain("/users/directory");
    expect(paths.some((p: string) => p.startsWith("/users/all"))).toBe(false);
  });

  it("shows the directory's full_name alongside the email", async () => {
    // The directory returns full_name at the top level; /users/all nested it
    // under `profile`. A stale reader would render the email only.
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN, TAG_ADMIN]));
    render(<PartnerFormContent mode="create" />);

    // The dropdown opens on input, not on focus.
    const picker = await screen.findByPlaceholderText(/Search by email or name/i);
    fireEvent.change(picker, { target: { value: "some" } });

    expect(await screen.findByText("someone@example.com")).toBeInTheDocument();
    expect(await screen.findByText("Someone")).toBeInTheDocument();
  });
});

describe("Payment Terms suffix", () => {
  it("keeps the input filling the wrapper the days suffix is positioned in", async () => {
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN, TAG_ADMIN]));
    render(<PartnerFormContent mode="create" />);

    const input = await screen.findByPlaceholderText("30");
    const suffix = screen.getByText("days");

    // Same positioning context, or `right-3` means nothing.
    expect(suffix.parentElement).toBe(input.parentElement);
    expect(input.parentElement).toHaveClass("relative");
    expect(input).toHaveClass("w-full");
    // ...and room reserved so the value never runs under the suffix.
    expect(input).toHaveClass("pr-10");
  });
});
