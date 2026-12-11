/**
 * Sales Price and Cost are never below zero.
 *
 * The server refuses a negative figure (`test_template_proxy.py`); the form
 * should not let one get as far as Save.
 */
import { render, screen, fireEvent } from "@/test-utils";
import { ProductTemplateForm } from "@/app/(dashboard)/products/components/ProductTemplateForm";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/products/new"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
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

jest.mock("@/lib/products", () => {
  const actual = jest.requireActual("@/lib/products");
  return {
    ...actual,
    fetchProductCategories: jest.fn(() => Promise.resolve([])),
    fetchUoMs: jest.fn(() => Promise.resolve({ items: [] })),
    getProductSettings: jest.fn(() => Promise.resolve({ id: "s1" })),
    listTemplateImages: jest.fn(() => Promise.resolve([])),
    createProductTemplate: jest.fn(),
    updateProductTemplate: jest.fn(),
  };
});

jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: () => null,
}));

import { createProductTemplate } from "@/lib/products";

const salesPrice = () => screen.getByLabelText(/^sales price$/i) as HTMLInputElement;
const cost = () => screen.getByLabelText(/^cost \(per/i) as HTMLInputElement;

function named() {
  render(<ProductTemplateForm mode="create" />);
  fireEvent.change(screen.getByLabelText(/product name/i), {
    target: { value: "Reagent B" },
  });
}

it("does not start at a figure below zero", () => {
  named();

  expect(salesPrice()).toHaveAttribute("min", "0");
  expect(cost()).toHaveAttribute("min", "0");
});

it("ignores the minus key", () => {
  named();

  const typed = fireEvent.keyDown(salesPrice(), { key: "-" });

  // `false` means the key was cancelled, so no minus reaches the field.
  expect(typed).toBe(false);
  expect(fireEvent.keyDown(cost(), { key: "-" })).toBe(false);
  expect(fireEvent.keyDown(cost(), { key: "5" })).toBe(true);
});

it("will not save a pasted negative price", () => {
  named();

  fireEvent.change(salesPrice(), { target: { value: "-5" } });

  expect(screen.getByText("Cannot be negative.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^save$/i })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
  expect(createProductTemplate).not.toHaveBeenCalled();
});

it("will not save a negative cost, and lets go once it is fixed", () => {
  named();

  fireEvent.change(cost(), { target: { value: "-1" } });
  expect(screen.getByRole("button", { name: /^save$/i })).toBeDisabled();

  fireEvent.change(cost(), { target: { value: "0" } });
  expect(screen.queryByText("Cannot be negative.")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^save$/i })).toBeEnabled();
});
