/**
 * SearchableSelect's `floating` list (2026-10-23): drawn over the page, so a
 * table or anything else that clips cannot cut it off; picking, pressing
 * elsewhere and Escape behave as they do in the plain list, which is
 * unchanged.
 */

import { fireEvent, render, screen } from "@/test-utils";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

const OPTIONS = [
  { value: "dog", label: "Beagle Dog" },
  { value: "rat", label: "Rat" },
];

function inClippingBox(floating: boolean, onChange = jest.fn()) {
  render(
    <div data-testid="box" style={{ overflow: "auto" }}>
      <SearchableSelect id="species" value="dog" onChange={onChange} options={OPTIONS} floating={floating} />
    </div>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Beagle Dog" }));
  return onChange;
}

it("draws the open list outside the box that holds the field", async () => {
  inClippingBox(true);
  const option = await screen.findByText("Rat");
  expect(screen.getByTestId("box")).not.toContainElement(option);
  expect(option.closest("[data-floating-list]")).toHaveStyle({ position: "fixed" });
});

it("picks from the floating list", async () => {
  const onChange = inClippingBox(true);
  fireEvent.mouseDown(await screen.findByText("Rat"));
  expect(onChange).toHaveBeenCalledWith("rat");
  expect(screen.queryByText("Rat")).not.toBeInTheDocument();
});

it("stays open while typing in its search box, and closes on a press elsewhere or Escape", async () => {
  inClippingBox(true);
  const search = await screen.findByPlaceholderText("Search…");
  fireEvent.mouseDown(search);
  fireEvent.change(search, { target: { value: "ra" } });
  expect(screen.getByText("Rat")).toBeInTheDocument();
  expect(screen.queryByText("Beagle Dog", { selector: "li span" })).not.toBeInTheDocument();

  fireEvent.mouseDown(document.body);
  expect(screen.queryByPlaceholderText("Search…")).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Beagle Dog" }));
  fireEvent.keyDown(await screen.findByPlaceholderText("Search…"), { key: "Escape" });
  expect(screen.queryByPlaceholderText("Search…")).not.toBeInTheDocument();
});

it("keeps the plain list inside the field's box, as before", async () => {
  inClippingBox(false);
  const option = await screen.findByText("Rat");
  expect(screen.getByTestId("box")).toContainElement(option);
  expect(option.closest("[data-floating-list]")).toBeNull();
});
