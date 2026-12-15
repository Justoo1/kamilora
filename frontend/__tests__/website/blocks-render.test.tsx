/**
 * The block components the public site and the editor's preview share: what
 * a visitor gets and what only the editor shows.
 */

import { render, screen } from "@testing-library/react";

import { BlockList } from "@/components/website/blocks/Blocks";
import { previewContext, type BlockContext } from "@/components/website/blocks/context";
import { newBlock, type Block, type MediaFile } from "@/lib/website-blocks";
import type { PreviewData, PublicPostCard } from "@/lib/website";

jest.mock("@/lib/website", () => ({ ...jest.requireActual("@/lib/website") }));

const SITE = {
  name: "Hilltop School",
  theme: { primary: "#1d4ed8", accent: "#f59e0b", background: "#ffffff", text: "#111827", fonts: "modern", buttons: "rounded", header: "light" },
  on_primary: "#ffffff",
  on_accent: "#111827",
  contact: { address: "12 Ridge Road", phone: "+233 20 000 0000", email: "office@hilltop.example", hours: null },
  social: {},
  time_zone: "Africa/Accra",
  turnstile_site_key: null,
} as unknown as BlockContext["site"];

function ctx(overrides: Partial<BlockContext> = {}): BlockContext {
  return { site: SITE, media: {}, forms: {}, news: {}, events: {}, sources: {}, assetBase: "/api", path: "/", preview: false, ...overrides };
}

const block = <T extends Block["type"]>(type: T, patch: object = {}, section: object = {}) => {
  const base = newBlock(type);
  return { ...base, ...patch, section: { ...base.section, ...section } } as Block;
};

const PICTURE: MediaFile = {
  id: "m1",
  url: "/uploads/website/c1/hall.jpg",
  kind: "image",
  alt_text: "The assembly hall",
  file_name: "hall.jpg",
  width: 1600,
  height: 900,
  sizes: { "480": "/uploads/website/c1/hall-480.jpg", "960": "/uploads/website/c1/hall-960.jpg" },
} as unknown as MediaFile;

const POST = (n: number, kind: "news" | "announcement" = "news"): PublicPostCard => ({
  title: `Post ${n}`,
  path: `/news/post-${n}`,
  kind,
  excerpt: null,
  is_pinned: false,
  published_at: "2026-03-01T09:00:00Z",
  cover: null,
});

describe("public page", () => {
  it("gives the first visible block the page's only h1", () => {
    render(
      <BlockList
        ctx={ctx()}
        blocks={[
          block("hero", { heading: "Hidden hero" }, { hidden: true }),
          block("hero", { heading: "Welcome to Hilltop" }),
          block("hero", { heading: "A second hero" }),
        ]}
      />,
    );
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1, name: "Welcome to Hilltop" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "A second hero" })).toBeInTheDocument();
    expect(screen.queryByText("Hidden hero")).not.toBeInTheDocument();
  });

  it("leaves no empty band for a block with nothing to show", () => {
    const { container } = render(
      <BlockList
        ctx={ctx()}
        blocks={[block("rich_text"), block("facts"), block("news"), block("events"), block("image"), block("source", { source: "school.term_dates" })]}
      />,
    );
    expect(container.querySelectorAll("section")).toHaveLength(0);
  });

  it("opens outside links in a new tab without handing over the opener, and site links in the same one", () => {
    render(
      <BlockList
        ctx={ctx()}
        blocks={[
          block("cta", {
            heading: "Join us",
            primary: { label: "Apply", href: "/apply" },
            secondary: { label: "Our exam board", href: "https://example.org/board" },
          }),
        ]}
      />,
    );
    const inside = screen.getByRole("link", { name: "Apply" });
    expect(inside).toHaveAttribute("href", "/apply");
    expect(inside).not.toHaveAttribute("target");
    const outside = screen.getByRole("link", { name: "Our exam board" });
    expect(outside).toHaveAttribute("target", "_blank");
    expect(outside).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("draws a picture from the site's own address with its description", () => {
    render(<BlockList ctx={ctx({ media: { m1: PICTURE } })} blocks={[block("image", { media_id: "m1", caption: "Our hall" })]} />);
    const img = screen.getByRole("img", { name: "The assembly hall" });
    expect(img.getAttribute("src")).toMatch(/^\/api\/uploads\/website\/c1\/hall/);
    expect(screen.getByText("Our hall")).toBeInTheDocument();
  });

  it("shows facts as label and value pairs", () => {
    render(<BlockList ctx={ctx()} blocks={[block("facts", { heading: "At a glance", items: [{ value: "320", label: "Pupils" }] })]} />);
    expect(screen.getByRole("heading", { level: 2, name: "At a glance" })).toBeInTheDocument();
    expect(screen.getByText("320").tagName).toBe("DD");
    expect(screen.getByText("Pupils").tagName).toBe("DT");
  });

  it("only embeds a video from its no-cookie player", () => {
    const { container } = render(
      <BlockList
        ctx={ctx()}
        blocks={[
          block("video", { url: "https://youtu.be/dQw4w9WgXcQ", provider: "youtube", video_id: "dQw4w9WgXcQ", caption: "Sports day" }),
          block("video", { url: "https://evil.example/x", provider: "youtube", video_id: '"><script>' }),
        ]}
      />,
    );
    const frames = container.querySelectorAll("iframe");
    expect(frames).toHaveLength(1);
    expect(frames[0]).toHaveAttribute("src", "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ");
    expect(frames[0]).toHaveAttribute("title", "Sports day");
  });
});

describe("editor preview", () => {
  it("shows a hidden block greyed and says what an empty block needs", () => {
    const { container } = render(
      <BlockList ctx={ctx({ preview: true })} blocks={[block("hero", { heading: "Hidden hero" }, { hidden: true }), block("rich_text"), block("facts")]} />,
    );
    expect(screen.getByText("Hidden hero").closest("section")).toHaveStyle({ opacity: "0.4" });
    expect(screen.getByText("Write some text.")).toBeInTheDocument();
    expect(screen.getByText("Add a few facts.")).toBeInTheDocument();
    expect(container.querySelectorAll("section")).toHaveLength(3);
  });

  it("gives each news block its own kind and count of posts", () => {
    const data = {
      site: SITE,
      news: [POST(1), POST(2, "announcement"), POST(3), POST(4)],
      events: [],
      forms: {},
      sources: {},
    } as unknown as PreviewData;
    const all = block("news", { count: 3, kind: "all" });
    const notices = block("news", { count: 3, kind: "announcement" });
    const made = previewContext([all, notices], data, {}, "http://api.test", "/");
    expect(made.preview).toBe(true);
    expect(made.news[all.id].map((p) => p.title)).toEqual(["Post 1", "Post 2", "Post 3"]);
    expect(made.news[notices.id].map((p) => p.title)).toEqual(["Post 2"]);
  });
});
