import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { HolidaysContent } from "@/app/(dashboard)/facility/components/planner/HolidaysContent";

/**
 * Facility → Configuration → Holidays: "Add public holidays" fills in the
 * public holidays of the country this deployment serves (the server picks it
 * from its region). The list is shown first; days already listed are kept.
 */

jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  usePathname: jest.fn(() => "/facility/config/holidays"),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: true, groups: [] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDate: (iso: string) => iso, settings: { timezone: "Africa/Nairobi" } }),
}));

jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

jest.mock("@/lib/facility-planner", () => {
  const actual = jest.requireActual("@/lib/facility-planner");
  return {
    ...actual,
    listHolidays: jest.fn().mockResolvedValue([]),
    listPublicHolidays: jest.fn(),
    addPublicHolidays: jest.fn(),
  };
});

import { addPublicHolidays, listPublicHolidays } from "@/lib/facility-planner";
import { toast } from "@/lib/toast";

const THIS_YEAR = Number(
  new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Nairobi", year: "numeric" }).format(new Date()),
);

beforeEach(() => {
  jest.clearAllMocks();
  (listPublicHolidays as jest.Mock).mockImplementation((year: number) =>
    Promise.resolve({
      country: "Kenya",
      country_code: "KE",
      year,
      holidays: [
        { day: `${year}-06-01`, name: "Madaraka Day", listed_as: null },
        { day: `${year}-12-12`, name: "Jamhuri Day", listed_as: null },
        { day: `${year}-12-25`, name: "Christmas Day", listed_as: "Facility closure" },
      ],
    }),
  );
  (addPublicHolidays as jest.Mock).mockResolvedValue({ country: "Kenya", year: THIS_YEAR, added: 2, skipped: 1 });
});

test("previews this year's holidays for the region and adds the missing ones", async () => {
  render(<HolidaysContent />);
  fireEvent.click(await screen.findByRole("button", { name: /add public holidays/i }));

  expect(await screen.findByText("Add Kenya public holidays")).toBeInTheDocument();
  expect(listPublicHolidays).toHaveBeenCalledWith(THIS_YEAR);
  expect(await screen.findByText("Jamhuri Day")).toBeInTheDocument();
  expect(screen.getByText("Already listed")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Add 2 holidays" }));
  await waitFor(() => expect(addPublicHolidays).toHaveBeenCalledWith(THIS_YEAR));
  expect(toast).toHaveBeenCalledWith(`Added 2 Kenya holidays for ${THIS_YEAR} (1 already listed).`);
});

test("next year can be added too", async () => {
  render(<HolidaysContent />);
  fireEvent.click(await screen.findByRole("button", { name: /add public holidays/i }));
  fireEvent.click(await screen.findByRole("button", { name: String(THIS_YEAR + 1) }));
  await waitFor(() => expect(listPublicHolidays).toHaveBeenCalledWith(THIS_YEAR + 1));
  fireEvent.click(await screen.findByRole("button", { name: "Add 2 holidays" }));
  await waitFor(() => expect(addPublicHolidays).toHaveBeenCalledWith(THIS_YEAR + 1));
});

test("nothing to add when every day is already listed", async () => {
  (listPublicHolidays as jest.Mock).mockResolvedValue({
    country: "Kenya",
    country_code: "KE",
    year: THIS_YEAR,
    holidays: [{ day: `${THIS_YEAR}-12-12`, name: "Jamhuri Day", listed_as: "Jamhuri Day" }],
  });
  render(<HolidaysContent />);
  fireEvent.click(await screen.findByRole("button", { name: /add public holidays/i }));
  expect(await screen.findByText(/All 1 are already listed/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Add holidays" })).toBeDisabled();
});
