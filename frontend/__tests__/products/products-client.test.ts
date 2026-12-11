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
  createUoMCategory,
  deleteUoMCategory,
  getProductSettings,
  updateProductSettings,
  updateUoMCategory,
} from "@/lib/products";

const mockApi = apiClient as jest.Mocked<typeof apiClient>;

describe("product settings client", () => {
  beforeEach(() => jest.clearAllMocks());

  it("getProductSettings calls GET /products/settings/", async () => {
    mockApi.get.mockResolvedValueOnce({ id: "1", pricelist_mode: "basic" });
    await getProductSettings();
    expect(mockApi.get).toHaveBeenCalledWith("/products/settings/");
  });

  it("updateProductSettings PUTs the payload to /products/settings/", async () => {
    mockApi.put.mockResolvedValueOnce({ id: "1", digits_product_price: 4 });
    await updateProductSettings({ digits_product_price: 4 });
    expect(mockApi.put).toHaveBeenCalledWith("/products/settings/", {
      digits_product_price: 4,
    });
  });
});

describe("UoM category update/delete", () => {
  beforeEach(() => jest.clearAllMocks());

  it("updateUoMCategory PATCHes the category by id", async () => {
    mockApi.patch.mockResolvedValueOnce({ id: "c1", name: "Weight", active: true });
    const res = await updateUoMCategory("c1", { name: "Weight" });
    expect(mockApi.patch).toHaveBeenCalledWith("/products/uom-categories/c1", { name: "Weight" });
    expect(res.name).toBe("Weight");
  });

  it("deleteUoMCategory DELETEs the category by id", async () => {
    mockApi.delete.mockResolvedValueOnce(undefined);
    await deleteUoMCategory("c1");
    expect(mockApi.delete).toHaveBeenCalledWith("/products/uom-categories/c1");
  });
});

describe("UoM category create", () => {
  beforeEach(() => jest.clearAllMocks());

  it("createUoMCategory POSTs the category with its base unit", async () => {
    mockApi.post.mockResolvedValueOnce({ id: "c2", name: "sam", active: true });
    await createUoMCategory({ name: "sam", reference_uom: { name: "sergio", rounding: "1" } });
    expect(mockApi.post).toHaveBeenCalledWith("/products/uom-categories", {
      name: "sam",
      reference_uom: { name: "sergio", rounding: "1" },
    });
  });
});
