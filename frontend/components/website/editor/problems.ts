/**
 * What is wrong with a block, in the words the server would use
 * (`backend/app/api/v1/website/blocks.py`). The editor shows these beside the
 * block and holds back the autosave while there are any, so a half-typed
 * link never turns into a refused save.
 *
 * Keys are a path into the block ("heading", "primary.href", "items.2.title")
 * so each form field can show its own message.
 */

import { hrefProblem, parseVideoUrl, type Block, type BlockLink } from "@/lib/website-blocks";

export type Problems = Record<string, string>;

function blank(value: string | null | undefined): boolean {
  return !value || !value.trim();
}

function link(problems: Problems, key: string, label: string, value: BlockLink | null) {
  if (!value) return;
  if (blank(value.label)) problems[`${key}.label`] = `${label} needs its words.`;
  if (blank(value.href)) problems[`${key}.href`] = `${label} needs an address.`;
  else {
    const bad = hrefProblem(value.href, label);
    if (bad) problems[`${key}.href`] = bad;
  }
}

function href(problems: Problems, key: string, value: string | null) {
  const bad = hrefProblem(value);
  if (bad) problems[key] = bad;
}

export function blockProblems(block: Block): Problems {
  const p: Problems = {};
  const s = block.section;
  if (s.background === "image" && !s.background_media_id) {
    p["section.background_media_id"] = "Choose a picture for the background.";
  }
  if (s.anchor && !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(s.anchor.trim().toLowerCase())) {
    p["section.anchor"] = "Anchor can only have lowercase letters, digits and hyphens.";
  }

  switch (block.type) {
    case "hero":
      if (blank(block.heading)) p.heading = "Heading is required.";
      link(p, "primary", "First button", block.primary);
      link(p, "secondary", "Second button", block.secondary);
      break;
    case "cta":
      if (blank(block.heading)) p.heading = "Heading is required.";
      link(p, "primary", "First button", block.primary);
      link(p, "secondary", "Second button", block.secondary);
      break;
    case "image":
      href(p, "href", block.href);
      break;
    case "image_text":
      link(p, "button", "Button", block.button);
      break;
    case "gallery":
      block.items.forEach((item, i) => {
        if (!item.media_id) p[`items.${i}.media_id`] = "Choose a picture.";
      });
      break;
    case "facts":
      block.items.forEach((item, i) => {
        if (blank(item.value)) p[`items.${i}.value`] = "Value is required.";
        if (blank(item.label)) p[`items.${i}.label`] = "Label is required.";
      });
      break;
    case "cards":
      block.items.forEach((item, i) => {
        if (blank(item.title)) p[`items.${i}.title`] = "Title is required.";
        const bad = hrefProblem(item.href);
        if (bad) p[`items.${i}.href`] = bad;
      });
      break;
    case "staff":
      block.items.forEach((item, i) => {
        if (blank(item.name)) p[`items.${i}.name`] = "Name is required.";
      });
      break;
    case "testimonials":
      block.items.forEach((item, i) => {
        if (blank(item.quote)) p[`items.${i}.quote`] = "Quote is required.";
        if (blank(item.name)) p[`items.${i}.name`] = "Name is required.";
      });
      break;
    case "faq":
      block.items.forEach((item, i) => {
        if (blank(item.question)) p[`items.${i}.question`] = "Question is required.";
      });
      break;
    case "map":
      if (!Number.isFinite(block.latitude) || block.latitude < -90 || block.latitude > 90) {
        p.latitude = "Latitude must be between -90 and 90.";
      }
      if (!Number.isFinite(block.longitude) || block.longitude < -180 || block.longitude > 180) {
        p.longitude = "Longitude must be between -180 and 180.";
      }
      if (!Number.isInteger(block.zoom) || block.zoom < 3 || block.zoom > 18) p.zoom = "Zoom must be between 3 and 18.";
      break;
    case "video":
      if (blank(block.url)) p.url = "Video address is required.";
      else if (!parseVideoUrl(block.url)) p.url = "Video address must be a YouTube or Vimeo link.";
      break;
    case "downloads":
      block.items.forEach((item, i) => {
        if (!item.media_id) p[`items.${i}.media_id`] = "Choose a document.";
        if (blank(item.title)) p[`items.${i}.title`] = "Title is required.";
      });
      break;
    case "news":
    case "events":
      if (!Number.isInteger(block.count) || block.count < 1 || block.count > 12) p.count = "Show between 1 and 12.";
      break;
    case "source":
      if (blank(block.source)) p.source = "Choose what to show.";
      break;
    default:
      break;
  }
  return p;
}

/** How many blocks of a page have something to fix. */
export function countProblemBlocks(blocks: Block[]): number {
  return blocks.filter((b) => Object.keys(blockProblems(b)).length > 0).length;
}
