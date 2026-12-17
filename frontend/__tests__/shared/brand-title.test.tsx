/**
 * The tab shows the company's name, and keeps showing it when Next.js puts
 * the root layout's default title (the product name) back on a navigation.
 * A title someone else set on purpose (a print's file name) is left alone.
 */

import { render, waitFor } from "@testing-library/react";
import { BrandProvider } from "@/context/brand-context";
import { apiClient } from "@/lib/api-client";
import { PRODUCT_NAME } from "@/lib/product";

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated" } }),
}));
jest.mock("@/lib/api-client", () => ({
  apiClient: { get: jest.fn() },
  API_BASE_URL: "",
}));

const get = apiClient.get as jest.Mock;

function setDefaultTitle(text: string) {
  let el = document.head.querySelector("title");
  if (!el) {
    el = document.createElement("title");
    document.head.appendChild(el);
  }
  el.textContent = text;
}

beforeEach(() => {
  get.mockResolvedValue({ company_name: "Oakteck High" });
  setDefaultTitle(PRODUCT_NAME);
});

it("shows the company's name and puts it back after the default returns", async () => {
  render(
    <BrandProvider>
      <div />
    </BrandProvider>,
  );
  await waitFor(() => expect(document.title).toBe("Oakteck High"));

  setDefaultTitle(PRODUCT_NAME); // what a client-side navigation does
  await waitFor(() => expect(document.title).toBe("Oakteck High"));

  setDefaultTitle("Invoice INV-0001"); // a print sets its own file name
  await new Promise((r) => setTimeout(r, 0));
  expect(document.title).toBe("Invoice INV-0001");
});
