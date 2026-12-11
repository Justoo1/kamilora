import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { AnimalListContent } from "@/app/(dashboard)/veterinary/components/AnimalListContent";
import { NAV_CONFIGS } from "@/lib/nav-configs";

/**
 * Veterinary Care → Animals (user feedback, 2026-11-19): an animal's Timeline
 * and Records are reached from Veterinary Care itself, not only from its page
 * in Test System Management.
 */

let mockParams = new URLSearchParams();
const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  useSearchParams: () => mockParams,
  useRouter: () => ({ push: mockPush, replace: jest.fn() }),
}));
jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  );
  Link.displayName = "Link";
  return Link;
});

const getTestSystems = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getTestSystems: (params: unknown) => getTestSystems(params),
  getSpeciesPolicies: async () => [],
}));
jest.mock("@/lib/hr", () => ({ getSpeciesList: async () => [] }));

beforeEach(() => {
  jest.clearAllMocks();
  mockParams = new URLSearchParams();
  window.history.replaceState(null, "", "/veterinary/animals");
  getTestSystems.mockResolvedValue({
    items: [
      {
        id: "a1",
        name: "1025556",
        species: { id: "s1", name: "Dog" },
        sex: "male",
        date_of_birth: "2023-01-01",
        date_of_death: null,
        current_weight_grams: "7800",
        weight_unit: "kilograms",
      },
    ],
    total: 1,
    page: 1,
    size: 25,
    pages: 1,
  });
});

it("is on the Veterinary Care menu", () => {
  const nav = NAV_CONFIGS.veterinary.nav;
  expect(nav).toContainEqual(
    expect.objectContaining({ label: "Animals", href: "/veterinary/animals" }),
  );
});

it("lists the living animals, each opening its page in Veterinary Care", async () => {
  render(<AnimalListContent />);
  const link = await screen.findByRole("link", { name: "1025556" });
  expect(link).toHaveAttribute("href", "/veterinary/animals/a1");
  expect(getTestSystems).toHaveBeenCalledWith(
    expect.objectContaining({ alive_only: true, include_archived: false }),
  );
});

it("searches by ID number, chip ID or PO number", async () => {
  render(<AnimalListContent />);
  await screen.findByRole("table");
  fireEvent.change(screen.getByLabelText("Search animals"), { target: { value: "AS2409" } });
  await waitFor(() =>
    expect(getTestSystems).toHaveBeenLastCalledWith(expect.objectContaining({ q: "AS2409", page: 1 })),
  );
});
