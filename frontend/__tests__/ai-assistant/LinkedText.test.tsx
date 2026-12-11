/**
 * Citations in an assistant reply become links to pages in Kamilora; anything
 * that is not an in-app path (an external URL, javascript:) stays plain text.
 */

import { render, screen } from "@/test-utils";
import {
  AssistantText,
  LinkedText,
} from "@/app/(dashboard)/ai-assistant/components/LinkedText";

it("links in-app citations and keeps the surrounding text", () => {
  render(
    <p>
      <LinkedText text="Wear gloves [KG:041:02 · Safety](/sop-tracker/documents/d-1) first." />
    </p>,
  );
  expect(screen.getByRole("link", { name: "KG:041:02 · Safety" })).toHaveAttribute(
    "href",
    "/sop-tracker/documents/d-1",
  );
  expect(screen.getByText(/Wear gloves/)).toBeInTheDocument();
  expect(screen.getByText(/first\./)).toBeInTheDocument();
});

it("leaves external and script links as text", () => {
  render(
    <p>
      <LinkedText text="[evil](javascript:alert(1)) and [site](https://example.com) and [proto](//example.com)" />
    </p>,
  );
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
  expect(screen.getByText(/\[evil\]\(javascript:alert\(1\)\)/)).toBeInTheDocument();
});

describe("AssistantText", () => {
  it("renders the bold list the assistant writes", () => {
    const { container } = render(
      <AssistantText
        text={
          "Here are the upcoming events you are part of:\n\n" +
          "- **Dose - IV Cannula/Catheter — RES/2026/00012**\n" +
          "- **Handling — RES/2026/00011**\n\n" +
          "Note that these are not ordered by date."
        }
      />,
    );
    const items = container.querySelectorAll("ul > li");
    expect(items).toHaveLength(2);
    expect(items[0].querySelector("strong")?.textContent).toBe(
      "Dose - IV Cannula/Catheter — RES/2026/00012",
    );
    expect(container.textContent).not.toContain("**");
    expect(screen.getByText("Note that these are not ordered by date.")).toBeInTheDocument();
  });

  it("numbers, italics, code, headings and tables", () => {
    const { container } = render(
      <AssistantText
        text={
          "## Summary\n1. First *step*\n2. Run `make migrate`\n\n" +
          "| Room | Free |\n|---|---|\n| B1 101 | 20 |"
        }
      />,
    );
    expect(container.querySelector("ol")?.children).toHaveLength(2);
    expect(container.querySelector("em")?.textContent).toBe("step");
    expect(container.querySelector("code")?.textContent).toBe("make migrate");
    expect(screen.getByText("Summary")).toBeInTheDocument();
    expect(container.querySelectorAll("tbody td")).toHaveLength(2);
    expect(screen.getByText("B1 101")).toBeInTheDocument();
  });

  it("never interprets HTML or outside links", () => {
    const { container } = render(
      <AssistantText text={"<b>not bold</b> and [site](https://example.com)"} />,
    );
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("a")).toBeNull();
    expect(container.textContent).toContain("<b>not bold</b>");
  });
});
