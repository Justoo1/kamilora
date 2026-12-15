/**
 * The page editor's rules with no screen: undo and redo, what stops a block
 * from being saved, moving a block, and the block helpers the editor and the
 * public site share.
 */

import { moveBlock } from "@/components/website/editor/BlockListPanel";
import { HISTORY_LIMIT, JOIN_WINDOW_MS, pushHistory, redo, startHistory, undo } from "@/components/website/editor/history";
import { blockProblems, countProblemBlocks } from "@/components/website/editor/problems";
import {
  BLOCK_TYPES,
  asBlocks,
  duplicateBlock,
  hrefProblem,
  newBlock,
  parseVideoUrl,
  videoEmbedUrl,
  type Block,
} from "@/lib/website-blocks";

jest.mock("@/lib/website", () => ({ ...jest.requireActual("@/lib/website") }));

// jsdom has no structuredClone; every browser the app supports does.
globalThis.structuredClone ??= <T,>(value: T): T => JSON.parse(JSON.stringify(value));

describe("history", () => {
  it("undoes and redoes a change", () => {
    let h = startHistory("a");
    h = pushHistory(h, "b", null, 1000);
    h = pushHistory(h, "c", null, 2000);
    expect(h.present).toBe("c");
    h = undo(h);
    expect(h.present).toBe("b");
    h = undo(h);
    expect(h.present).toBe("a");
    expect(undo(h)).toBe(h);
    h = redo(redo(h));
    expect(h.present).toBe("c");
    expect(redo(h)).toBe(h);
  });

  it("joins quick edits to the same field into one step", () => {
    let h = startHistory("");
    h = pushHistory(h, "H", "b1:heading", 1000);
    h = pushHistory(h, "He", "b1:heading", 1000 + JOIN_WINDOW_MS - 1);
    h = pushHistory(h, "Hel", "b1:heading", 1000 + 2 * JOIN_WINDOW_MS - 2);
    expect(h.past).toEqual([""]);
    expect(undo(h).present).toBe("");
  });

  it("starts a new step for another field, after a pause, and for a change with no key", () => {
    let h = startHistory("0");
    h = pushHistory(h, "1", "b1:heading", 1000);
    h = pushHistory(h, "2", "b1:text", 1100);
    h = pushHistory(h, "3", "b1:text", 1100 + JOIN_WINDOW_MS);
    h = pushHistory(h, "4", null, 1100 + JOIN_WINDOW_MS + 1);
    h = pushHistory(h, "5", null, 1100 + JOIN_WINDOW_MS + 2);
    expect(h.past).toEqual(["0", "1", "2", "3", "4"]);
  });

  it("does not join onto an undone state, and a new change drops what could be redone", () => {
    let h = startHistory("a");
    h = pushHistory(h, "b", "k", 1000);
    h = pushHistory(h, "c", null, 1001);
    h = undo(h);
    h = pushHistory(h, "d", "k", 1002);
    expect(h.past).toEqual(["a", "b"]);
    expect(h.future).toEqual([]);
  });

  it("ignores a change to the same value and keeps at most the limit of steps", () => {
    let h = startHistory(0);
    expect(pushHistory(h, 0)).toBe(h);
    for (let i = 1; i <= HISTORY_LIMIT + 20; i++) h = pushHistory(h, i, null, i);
    expect(h.past).toHaveLength(HISTORY_LIMIT);
    expect(h.past[0]).toBe(20);
  });
});

describe("moveBlock", () => {
  const blocks = ["a", "b", "c"].map((id) => ({ ...newBlock("spacer"), id }));
  const ids = (list: Block[]) => list.map((b) => b.id).join("");

  it("moves a block up and down", () => {
    expect(ids(moveBlock(blocks, 0, 2))).toBe("bca");
    expect(ids(moveBlock(blocks, 2, 0))).toBe("cab");
  });

  it("changes nothing for a move that goes nowhere", () => {
    expect(moveBlock(blocks, 1, 1)).toBe(blocks);
    expect(moveBlock(blocks, 0, 3)).toBe(blocks);
    expect(moveBlock(blocks, -1, 0)).toBe(blocks);
  });
});

describe("block problems", () => {
  it("finds none in a new block of most kinds", () => {
    // A new video has no address yet and new live content has nothing chosen.
    const incomplete = new Set(["video", "source"]);
    for (const type of BLOCK_TYPES) {
      const found = blockProblems(newBlock(type));
      if (incomplete.has(type)) expect(Object.keys(found).length).toBeGreaterThan(0);
      else expect(found).toEqual({});
    }
  });

  it("names the field of each item with something missing", () => {
    const facts = { ...newBlock("facts"), items: [{ value: "320", label: "Pupils" }, { value: " ", label: "" }] } as Block;
    expect(blockProblems(facts)).toEqual({ "items.1.value": "Value is required.", "items.1.label": "Label is required." });
  });

  it("refuses a video link that is not YouTube or Vimeo, and numbers out of range", () => {
    expect(blockProblems({ ...newBlock("video"), url: "https://example.com/v/1" } as Block).url).toBe(
      "Video address must be a YouTube or Vimeo link.",
    );
    expect(blockProblems({ ...newBlock("video"), url: "https://youtu.be/dQw4w9WgXcQ" } as Block)).toEqual({});
    expect(blockProblems({ ...newBlock("map"), latitude: 91, zoom: 2 } as Block)).toEqual({
      latitude: "Latitude must be between -90 and 90.",
      zoom: "Zoom must be between 3 and 18.",
    });
    expect(blockProblems({ ...newBlock("news"), count: 0 } as Block).count).toBe("Show between 1 and 12.");
  });

  it("counts the blocks with a problem, not the problems", () => {
    const blocks = [newBlock("hero"), newBlock("video"), { ...newBlock("map"), latitude: 200, longitude: 200 } as Block];
    expect(countProblemBlocks(blocks)).toBe(2);
  });
});

describe("block helpers", () => {
  it("reads a video address the way the server does", () => {
    expect(parseVideoUrl("https://www.youtube.com/watch?v=dQw4w9WgXcQ")).toEqual({ provider: "youtube", video_id: "dQw4w9WgXcQ" });
    expect(parseVideoUrl("https://youtu.be/dQw4w9WgXcQ")).toEqual({ provider: "youtube", video_id: "dQw4w9WgXcQ" });
    expect(parseVideoUrl("https://vimeo.com/123456789")).toEqual({ provider: "vimeo", video_id: "123456789" });
    expect(parseVideoUrl("javascript:alert(1)")).toBeNull();
    expect(parseVideoUrl("not a link")).toBeNull();
  });

  it("only embeds from the two video sites, on their no-cookie players", () => {
    expect(videoEmbedUrl({ provider: "youtube", video_id: "dQw4w9WgXcQ" })).toBe("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ");
    expect(videoEmbedUrl({ provider: "vimeo", video_id: "123456789" })).toBe("https://player.vimeo.com/video/123456789");
    expect(videoEmbedUrl({ provider: "youtube", video_id: 'x"onload="1' })).toBeNull();
    expect(videoEmbedUrl({ provider: null, video_id: null })).toBeNull();
  });

  it("accepts site paths, anchors, web, mail and phone links and nothing else", () => {
    for (const ok of ["/about", "#fees", "https://example.com", "http://example.com", "mailto:a@b.co", "tel:+233200000000", "", null]) {
      expect(hrefProblem(ok)).toBeNull();
    }
    for (const bad of ["javascript:alert(1)", "example.com", "/a b", "data:text/html,x"]) {
      expect(hrefProblem(bad)).toBe("Link must start with /, #, http://, https://, mailto: or tel:.");
    }
  });

  it("gives stored blocks a whole section and drops what is not a block", () => {
    const blocks = asBlocks([{ id: "b1", type: "spacer", size: "small", line: false, section: { hidden: true } }, null, "x", { id: "nope" }]);
    expect(blocks).toHaveLength(1);
    expect(blocks[0].section.hidden).toBe(true);
    expect(blocks[0].section.width).toBeDefined();
    expect(asBlocks(null)).toEqual([]);
  });

  it("copies a block with its own id and its own items", () => {
    const facts = { ...newBlock("facts"), items: [{ value: "1", label: "One" }] } as Extract<Block, { type: "facts" }>;
    const copy = duplicateBlock(facts) as typeof facts;
    expect(copy.id).not.toBe(facts.id);
    expect(copy.items).toEqual(facts.items);
    expect(copy.items).not.toBe(facts.items);
  });
});
