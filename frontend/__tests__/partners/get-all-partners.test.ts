/**
 * getAllPartners reads every page at Partners' own limit of 100. Asking for one
 * bigger page fails the whole list (422), which left Projects' Client and
 * Sponsor boxes empty.
 */
import { apiClient } from "@/lib/api-client";
import { getAllPartners } from "@/lib/partners";

jest.mock("@/lib/api-client", () => ({ apiClient: { get: jest.fn() } }));

const get = apiClient.get as jest.Mock;

describe("getAllPartners", () => {
  beforeEach(() => get.mockReset());

  it("asks for pages of 100 and joins them", async () => {
    get.mockImplementation((url: string) => {
      const page = Number(new URL(url, "http://x").searchParams.get("page"));
      const items = page === 1 ? [{ id: "a" }, { id: "b" }] : page === 2 ? [{ id: "c" }] : [];
      return Promise.resolve({ items, total: 3, page, size: 100, pages: 2 });
    });
    const all = await getAllPartners({ is_customer: true });
    expect(all.items.map((p) => p.id)).toEqual(["a", "b", "c"]);
    expect(get).toHaveBeenCalledTimes(2);
    for (const [url] of get.mock.calls) {
      const params = new URL(url, "http://x").searchParams;
      expect(params.get("size")).toBe("100");
      expect(params.get("is_customer")).toBe("true");
    }
  });

  it("makes one request when everything fits on a page", async () => {
    get.mockResolvedValue({ items: [{ id: "a" }], total: 1, page: 1, size: 100, pages: 1 });
    expect((await getAllPartners()).items).toHaveLength(1);
    expect(get).toHaveBeenCalledTimes(1);
  });
});
