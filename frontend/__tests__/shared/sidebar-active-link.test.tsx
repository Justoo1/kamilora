import { render } from "@/test-utils";
import { AppSidebar } from "@/components/shared/AppSidebar";

/**
 * Which sidebar entry is highlighted.
 *
 * Two rules interact, and getting one wrong silently breaks the other:
 *
 * 1. **Most specific wins.** Ten modules have an app-root link (`/environmental`,
 *    `/inventory`, `/partners`, …) and that path is a prefix of every page in
 *    the module, so a plain `startsWith` lights "Dashboard" up on every screen.
 * 2. **A bare-path link yields to a query-pinned sibling.** `/partners` and
 *    `/partners?role=customer` are different entries on the same path; on the
 *    filtered URL only the second should be lit.
 *
 * Rule 2 used to be written as "a bare-path link is inactive whenever the URL
 * has *any* query string". That looks equivalent and is not: a page carrying
 * its own filters in the URL (Monitoring's `window`/`tz`, say) reported itself
 * inactive, which withdrew it from rule 1's most-specific comparison, which
 * handed the highlight to the app-root link. The symptom was "Dashboard is
 * highlighted while I am on Monitoring", and it appeared only once a filter had
 * been touched — which is why it survived review.
 *
 * These assert on `aria-current="page"`, which is what the highlight is driven
 * from, so they also pin the accessibility behaviour.
 */

const mockPathname = jest.fn(() => "/environmental");
const mockSearchParams = jest.fn(() => new URLSearchParams());

jest.mock("next/navigation", () => ({
  usePathname: () => mockPathname(),
  useSearchParams: () => mockSearchParams(),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

const asAdmin = {
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
};

/** The nav entry currently marked `aria-current="page"`, by its visible text. */
function activeLabel(): string | null {
  const current = document.querySelector('[aria-current="page"]');
  return current?.textContent?.trim() ?? null;
}

function at(pathname: string, query = "") {
  mockPathname.mockReturnValue(pathname);
  mockSearchParams.mockReturnValue(new URLSearchParams(query));
}

beforeEach(() => {
  mockUseAuth.mockReturnValue(asAdmin);
});

describe("sidebar active link", () => {
  it("highlights the app-root link on the app root", () => {
    at("/environmental");
    render(<AppSidebar appId="environmental" />);
    expect(activeLabel()).toBe("Dashboard");
  });

  it("highlights the page you are on, not the app root", () => {
    at("/environmental/monitoring");
    render(<AppSidebar appId="environmental" />);
    expect(activeLabel()).toBe("Monitoring");
  });

  it("still highlights it once that page puts its filters in the URL", () => {
    // The reported bug. Monitoring's window and timezone pickers are URL
    // filters, so any non-default choice puts a query string on a path that
    // has no query-pinned sibling anywhere in the nav.
    at("/environmental/monitoring", "window=72&tz=Atlantic/Reykjavik");
    render(<AppSidebar appId="environmental" />);
    expect(activeLabel()).toBe("Monitoring");
  });

  it("keeps a detail page attached to its list entry", () => {
    at("/environmental/devices/771eea07-d044-4c47-951d-70e143fe988e");
    render(<AppSidebar appId="environmental" />);
    expect(activeLabel()).toBe("Devices");
  });

  it("does not highlight the app root from a nested configuration page", () => {
    at("/environmental/configuration/thresholds");
    render(<AppSidebar appId="environmental" />);
    expect(activeLabel()).not.toBe("Dashboard");
  });
});

describe("sidebar active link — query-pinned siblings", () => {
  it("gives a filtered URL to the sibling that pins it, not the bare path", () => {
    at("/partners", "role=customer");
    render(<AppSidebar appId="partners" />);
    expect(activeLabel()).toBe("Customers");
  });

  it("gives the bare path back when no filter is applied", () => {
    at("/partners");
    render(<AppSidebar appId="partners" />);
    expect(activeLabel()).toBe("All Partners");
  });

  it("ignores a query param no sibling pins", () => {
    // `page=2` belongs to the list's own pagination. It must not hand the
    // highlight to a sibling or withdraw it from the entry you are on.
    at("/partners", "page=2");
    render(<AppSidebar appId="partners" />);
    expect(activeLabel()).toBe("All Partners");
  });
});

/** Every nav entry marked `aria-current="page"` — there must be exactly one. */
function highlighted(): string[] {
  return Array.from(document.querySelectorAll('nav a[aria-current="page"]')).map(
    (a) => a.textContent?.trim() ?? "",
  );
}

describe("sidebar active link — queries the menu does not claim", () => {
  // Opening Test Systems from an Overview card adds ?species_id=…. The sidebar
  // used to drop Test Systems for it and light Overview instead, because /tests
  // is a prefix of the path.
  it("is Overview on the Test System Management overview", () => {
    at("/tests");
    render(<AppSidebar appId="test-management" />);
    expect(highlighted()).toEqual(["Overview"]);
  });

  it("is Test Systems when an Overview card opens the list for a species", () => {
    at("/tests/test-systems", "species_id=s1");
    render(<AppSidebar appId="test-management" />);
    expect(highlighted()).toEqual(["Test Systems"]);
  });

  it("is Test Systems for a card's filtered row too", () => {
    at("/tests/test-systems", "species_id=s1&available=1&sex=male");
    render(<AppSidebar appId="test-management" />);
    expect(highlighted()).toEqual(["Test Systems"]);
  });

  it("is Test Systems on an animal's own page", () => {
    at("/tests/test-systems/a1");
    render(<AppSidebar appId="test-management" />);
    expect(highlighted()).toEqual(["Test Systems"]);
  });

  it("stays on the plain entry for a query no entry claims", () => {
    at("/partners", "q=acme");
    render(<AppSidebar appId="partners" />);
    expect(highlighted()).toEqual(["All Partners"]);
  });
});
