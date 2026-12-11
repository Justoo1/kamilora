/**
 * A modal taller than the screen has to stay reachable.
 *
 * `Modal` had no height limit anywhere: the panel simply grew. Setting a
 * product category's Inventory Valuation to Automated reveals five account
 * pickers, and at that point the form ran off the top and bottom of the screen
 * with Save and Cancel somewhere below the fold. The overlay is
 * `fixed inset-0`, so the page behind could not be scrolled to bring them back
 * either — the buttons were simply gone.
 *
 * jsdom has no layout, so there is nothing to measure here. What is checked is
 * the contract that produces the behaviour: the panel is capped against the
 * viewport, and the region holding the caller's content scrolls.
 */

import { render, screen } from "@/test-utils";
import { Modal } from "@/components/shared/Modal";

const open = (children: React.ReactNode = <p>body</p>) =>
  render(
    <Modal open onClose={() => {}} title="Tall Form">
      {children}
    </Modal>,
  );

/** The panel: the bordered card, not the backdrop. */
const panel = () =>
  screen.getByRole("heading", { name: "Tall Form" }).closest("div")
    ?.parentElement as HTMLElement;

it("caps the panel against the viewport", () => {
  open();

  /* dvh, not vh: on a phone the address bar collapses, and `vh` measures the
     taller state — so the last row of a full-height modal sits under it. */
  expect(panel().className).toMatch(/max-h-\[calc\(100dvh-2rem\)\]/);
});

it("scrolls the content rather than overflowing it", () => {
  open(<button>Save</button>);

  const body = screen.getByRole("button", { name: "Save" })
    .parentElement as HTMLElement;

  expect(body.className).toContain("overflow-y-auto");
  /* Without `min-h-0` a flex child refuses to shrink below its content, so the
     cap above would be ignored and the overflow rule would never engage. */
  expect(body.className).toContain("min-h-0");
});

it("keeps the title visible while the body scrolls", () => {
  open();

  const header = screen.getByRole("heading", { name: "Tall Form" })
    .parentElement as HTMLElement;

  /* The header must not shrink or scroll away — it is the only thing naming
     what the form in front of you is. */
  expect(header.className).toContain("shrink-0");
});

it("still renders what the caller passed", () => {
  open(
    <>
      <label htmlFor="acct">Stock Valuation Account</label>
      <input id="acct" />
      <button>Save</button>
    </>,
  );

  expect(screen.getByLabelText(/stock valuation account/i)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
});
