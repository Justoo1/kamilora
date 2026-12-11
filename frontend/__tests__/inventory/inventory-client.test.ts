jest.mock("@/lib/api-client", () => ({
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    put: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
  },
}));

import { apiClient } from "@/lib/api-client";
import {
  fetchStockLocations,
  fetchStockLocation,
  createStockLocation,
  updateStockLocation,
  deleteStockLocation,
  fetchStockQuants,
  fetchWarehouses,
  fetchPickingTypes,
  getInventorySettings,
  updateInventorySettings,
} from "@/lib/inventory";

const mockApi = apiClient as jest.Mocked<typeof apiClient>;

const page = (items: unknown[], overrides: object = {}) => ({
  items,
  total: items.length,
  page: 1,
  size: 100,
  pages: 1,
  ...overrides,
});

beforeEach(() => jest.clearAllMocks());

describe("locations client", () => {
  it("fetchStockLocations requests page 1 at the max page size", async () => {
    mockApi.get.mockResolvedValueOnce(page([{ id: "l1" }]));
    const rows = await fetchStockLocations();
    expect(mockApi.get).toHaveBeenCalledWith(
      "/inventory/locations?size=100&page=1",
    );
    expect(rows).toHaveLength(1);
  });

  it("fetchStockLocations walks every page instead of truncating", async () => {
    mockApi.get
      .mockResolvedValueOnce(page([{ id: "l1" }], { pages: 2 }))
      .mockResolvedValueOnce(page([{ id: "l2" }], { pages: 2, page: 2 }));

    const rows = await fetchStockLocations();

    expect(mockApi.get).toHaveBeenCalledTimes(2);
    expect(mockApi.get).toHaveBeenNthCalledWith(
      2,
      "/inventory/locations?size=100&page=2",
    );
    expect(rows.map((r) => r.id)).toEqual(["l1", "l2"]);
  });

  it("fetchStockLocations forwards search and usage filters", async () => {
    mockApi.get.mockResolvedValueOnce(page([]));
    await fetchStockLocations({ q: "Shelf", usage: "internal" });
    expect(mockApi.get).toHaveBeenCalledWith(
      "/inventory/locations?size=100&page=1&q=Shelf&usage=internal",
    );
  });

  it("fetchStockLocation GETs a single location by id", async () => {
    mockApi.get.mockResolvedValueOnce({ id: "l1" });
    await fetchStockLocation("l1");
    expect(mockApi.get).toHaveBeenCalledWith("/inventory/locations/l1");
  });

  it("createStockLocation POSTs the payload", async () => {
    mockApi.post.mockResolvedValueOnce({ id: "l2" });
    await createStockLocation({
      name: "Shelf 4",
      location_id: "l1",
    });
    expect(mockApi.post).toHaveBeenCalledWith("/inventory/locations", {
      name: "Shelf 4",
      location_id: "l1",
    });
  });

  it("updateStockLocation PATCHes by id", async () => {
    mockApi.patch.mockResolvedValueOnce({ id: "l1", name: "Cellar" });
    await updateStockLocation("l1", { name: "Cellar" });
    expect(mockApi.patch).toHaveBeenCalledWith("/inventory/locations/l1", {
      name: "Cellar",
    });
  });

  it("deleteStockLocation DELETEs by id", async () => {
    mockApi.delete.mockResolvedValueOnce(undefined);
    await deleteStockLocation("l1");
    expect(mockApi.delete).toHaveBeenCalledWith("/inventory/locations/l1");
  });
});

describe("stock quants client", () => {
  it("fetchStockQuants requests page 1 at the max page size", async () => {
    mockApi.get.mockResolvedValueOnce(page([{ id: "q1" }]));
    const rows = await fetchStockQuants();
    expect(mockApi.get).toHaveBeenCalledWith("/inventory/quants?size=100&page=1");
    expect(rows).toHaveLength(1);
  });

  it("fetchStockQuants walks every page", async () => {
    mockApi.get
      .mockResolvedValueOnce(page([{ id: "q1" }], { pages: 2 }))
      .mockResolvedValueOnce(page([{ id: "q2" }], { pages: 2, page: 2 }));

    const rows = await fetchStockQuants();

    expect(mockApi.get).toHaveBeenCalledTimes(2);
    expect(rows.map((r) => r.id)).toEqual(["q1", "q2"]);
  });

  it("fetchStockQuants forwards search and filters", async () => {
    mockApi.get.mockResolvedValueOnce(page([]));
    await fetchStockQuants({ q: "Varnish", locationId: "l1", productId: "v1" });
    expect(mockApi.get).toHaveBeenCalledWith(
      "/inventory/quants?size=100&page=1&q=Varnish&location_id=l1&product_id=v1",
    );
  });
});

describe("warehouse + picking types client", () => {
  it("fetchWarehouses unwraps the page", async () => {
    mockApi.get.mockResolvedValueOnce(page([{ id: "w1", code: "WH" }]));
    const rows = await fetchWarehouses();
    expect(mockApi.get).toHaveBeenCalledWith("/inventory/warehouses?size=100");
    expect(rows[0].code).toBe("WH");
  });

  it("fetchPickingTypes unwraps the page", async () => {
    mockApi.get.mockResolvedValueOnce(page([{ id: "t1", code: "incoming" }]));
    const rows = await fetchPickingTypes();
    expect(mockApi.get).toHaveBeenCalledWith("/inventory/picking-types?size=100");
    expect(rows[0].code).toBe("incoming");
  });
});

describe("settings client", () => {
  it("getInventorySettings calls GET /inventory/settings/", async () => {
    mockApi.get.mockResolvedValueOnce({ id: "s1", storage_locations: true });
    await getInventorySettings();
    expect(mockApi.get).toHaveBeenCalledWith("/inventory/settings/");
  });

  it("updateInventorySettings PUTs the payload", async () => {
    mockApi.put.mockResolvedValueOnce({ id: "s1", storage_locations: false });
    await updateInventorySettings({ storage_locations: false });
    expect(mockApi.put).toHaveBeenCalledWith("/inventory/settings/", {
      storage_locations: false,
    });
  });
});
