/**
 * What a block needs to draw itself, the same on the public site and in the
 * editor's preview: the site's look and details, the files its ids point at
 * and the live content it asks for (keyed by block id).
 */

import type { Block, MediaFile } from "@/lib/website-blocks";
import type {
  PreviewData,
  PublicEventCard,
  PublicForm,
  PublicPostCard,
  PublicSite,
} from "@/lib/website";

export interface BlockContext {
  site: PublicSite;
  media: Record<string, MediaFile>;
  forms: Record<string, PublicForm>;
  news: Record<string, PublicPostCard[]>;
  events: Record<string, PublicEventCard[]>;
  sources: Record<string, Record<string, unknown>>;
  /** Where stored files are from this page: "/api" on a public site, the
   *  API's origin inside the app. */
  assetBase: string;
  /** The page's path, sent with a form so staff see where it was filled in. */
  path: string;
  /** In the editor: hidden blocks show greyed, empty ones say what is
   *  missing, forms don't send. */
  preview: boolean;
}

/** The editor's context for a draft: slices the preview data per block the
 *  way the server does for a public page. */
export function previewContext(
  blocks: Block[],
  data: PreviewData,
  media: Record<string, MediaFile>,
  assetBase: string,
  path: string,
): BlockContext {
  const forms: BlockContext["forms"] = {};
  const news: BlockContext["news"] = {};
  const events: BlockContext["events"] = {};
  const sources: BlockContext["sources"] = {};
  for (const block of blocks) {
    if (block.type === "form" && block.form_id && data.forms[block.form_id]) {
      forms[block.id] = data.forms[block.form_id];
    } else if (block.type === "news") {
      news[block.id] = data.news
        .filter((p) => block.kind === "all" || p.kind === block.kind)
        .slice(0, block.count);
    } else if (block.type === "events") {
      events[block.id] = data.events.slice(0, block.count);
    } else if (block.type === "source" && data.sources[block.source]) {
      sources[block.id] = data.sources[block.source];
    }
  }
  return { site: data.site, media, forms, news, events, sources, assetBase, path, preview: true };
}
