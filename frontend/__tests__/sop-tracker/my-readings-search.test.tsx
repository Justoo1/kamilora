/** Procedures → My Readings: a search box (version code or SOP name) and a
 *  document-type filter, both sent to the server and kept in the URL; the
 *  status tabs count what the search found. */

import { fireEvent, render, screen, waitFor } from "@/test-utils";

import SopReadingsPage from "@/app/(dashboard)/sop-tracker/readings/page";

const mockReplace = jest.fn();
let mockParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: mockReplace })),
  usePathname: jest.fn(() => "/sop-tracker/readings"),
  useSearchParams: jest.fn(() => mockParams),
}));

jest.mock("@/components/shared/PermissionGate", () => ({
  PermissionGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDateTime: (iso: string) => iso }),
}));

const reading = (id: string, code: string, name: string, read_status = "unread") => ({
  id,
  user_id: "u1",
  version_id: `v-${id}`,
  document_id: `d-${id}`,
  document_name: name,
  version_code: code,
  status: "new",
  read_status,
  date_read: null,
  is_printed: false,
  has_viewed: false,
  viewed_at: null,
  active: true,
  created_at: "2026-11-01T00:00:00Z",
  updated_at: "2026-11-01T00:00:00Z",
  attachment_count: 0,
});

const ALL = [
  reading("1", "QA:001:02", "Document Control"),
  reading("2", "VT:004:01", "Necropsy", "read"),
];

const mockGetMyReadings = jest.fn();
jest.mock("@/lib/sop-tracker", () => ({
  fetchAllPages: async (fetcher: (p: number) => Promise<{ items: unknown[] }>) =>
    (await fetcher(1)).items,
  getMyReadings: (p: { q?: string; type_id?: string }) => mockGetMyReadings(p),
  getDocumentTypes: () =>
    Promise.resolve({
      items: [
        { id: "t-qa", name: "Quality Assurance", code_prefix: "QA" },
        { id: "t-vt", name: "Veterinary", code_prefix: "VT" },
      ],
    }),
  fetchSopVersionPdf: jest.fn(),
  markReadingRead: jest.fn(),
  markReadingViewed: jest.fn(),
}));

beforeEach(() => {
  jest.clearAllMocks();
  window.history.replaceState(null, "", "/sop-tracker/readings");
  mockParams = new URLSearchParams();
  mockGetMyReadings.mockImplementation(({ q, type_id }: { q?: string; type_id?: string }) => {
    let items = ALL;
    if (q) items = items.filter((r) => `${r.version_code} ${r.document_name}`.toLowerCase().includes(q.toLowerCase()));
    if (type_id) items = items.filter((r) => r.version_code.startsWith(type_id === "t-qa" ? "QA" : "VT"));
    return Promise.resolve({ items, total: items.length, page: 1, size: 100, pages: 1 });
  });
});

it("searches by version code on the server and keeps it in the URL", async () => {
  mockParams = new URLSearchParams("tab=unread");
  render(<SopReadingsPage />);
  expect(await screen.findByText("QA:001:02")).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("Search readings"), { target: { value: "vt:004" } });
  await waitFor(() =>
    expect(mockGetMyReadings).toHaveBeenLastCalledWith(expect.objectContaining({ q: "vt:004" })),
  );
  expect(window.location.search).toContain("q=vt%3A004");
  // The match is a read one: the Read tab counts it, the Unread tab is empty.
  fireEvent.click(await screen.findByRole("button", { name: /^Read\s*1$/ }));
  expect(await screen.findByText("VT:004:01")).toBeInTheDocument();
  expect(screen.queryByText("QA:001:02")).not.toBeInTheDocument();
});

it("filters by document type from the URL", async () => {
  mockParams = new URLSearchParams("type=t-qa&tab=all");
  render(<SopReadingsPage />);
  expect(await screen.findByText("QA:001:02")).toBeInTheDocument();
  expect(mockGetMyReadings).toHaveBeenCalledWith(expect.objectContaining({ type_id: "t-qa" }));
  expect(screen.queryByText("VT:004:01")).not.toBeInTheDocument();
});

it("says nothing matched, and offers to clear, when the search finds nothing", async () => {
  mockParams = new URLSearchParams("q=zzz");
  render(<SopReadingsPage />);
  expect(await screen.findByText("No matching readings")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /clear/i })).toBeInTheDocument();
});

it("puts Updated Versions first and always opens on it", async () => {
  mockGetMyReadings.mockResolvedValue({
    items: [reading("1", "QA:001:02", "Document Control"), reading("3", "QA:002:04", "Gowning", "updated")],
    total: 2,
    page: 1,
    size: 100,
    pages: 1,
  });
  render(<SopReadingsPage />);
  expect(await screen.findByText("QA:002:04")).toBeInTheDocument();
  const tabs = screen.getAllByRole("button").map((b) => b.textContent ?? "");
  const updated = tabs.findIndex((t) => t.startsWith("Updated Versions"));
  const unread = tabs.findIndex((t) => t.startsWith("Unread"));
  expect(updated).toBeGreaterThanOrEqual(0);
  expect(updated).toBeLessThan(unread);
  expect(screen.queryByText("QA:001:02")).not.toBeInTheDocument(); // the unread one is on its own tab
});

it("arriving from a notification, searches for that SOP's version", async () => {
  mockParams = new URLSearchParams("document_id=d-3");
  mockGetMyReadings.mockImplementation((p: { document_id?: string; q?: string }) => {
    const all = [reading("3", "QA:002:04", "Gowning", "updated")];
    const items = p.q ? all.filter((r) => r.version_code === p.q) : all;
    return Promise.resolve({ items, total: items.length, page: 1, size: 100, pages: 1 });
  });
  render(<SopReadingsPage />);
  await waitFor(() =>
    expect(mockGetMyReadings).toHaveBeenCalledWith(expect.objectContaining({ document_id: "d-3" })),
  );
  await waitFor(() =>
    expect(
      (screen.getByPlaceholderText(/Search by version code/i) as HTMLInputElement).value,
    ).toBe("QA:002:04"),
  );
  // Updated Versions is the default tab, so it stays out of the URL.
  expect(window.location.search).not.toContain("document_id");
  expect(screen.getByText("QA:002:04")).toBeInTheDocument();
});

it("opens on Updated Versions even when it is empty", async () => {
  render(<SopReadingsPage />);
  await waitFor(() => expect(mockGetMyReadings).toHaveBeenCalled());
  // ALL has an unread and a read reading, no updated one: neither shows.
  await waitFor(() => expect(screen.queryByText("QA:001:02")).not.toBeInTheDocument());
  expect(screen.queryByText("VT:004:01")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^Updated Versions/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});
