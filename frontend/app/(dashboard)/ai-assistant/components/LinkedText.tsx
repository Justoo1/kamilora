import Link from "next/link";
import type { ReactNode } from "react";

// A small Markdown renderer for assistant replies — the handful of things the
// model actually writes: **bold**, *italic*, `code`, headings, bulleted and
// numbered lists, simple tables and in-app links [label](/path). Everything
// is built as React elements from text, never as HTML, so nothing in a reply
// (or in a record it quotes) can inject markup. Links go to paths inside Kamilora
// only; an external URL, javascript: or // stays plain text.

const INLINE =
  /(\*\*[^*\n]+?\*\*|\*[^*\s][^*\n]*?\*|`[^`\n]+?`|\[[^\]\n]{1,200}\]\(\/(?!\/)[^\s)]{0,300}\))/g;
const LINK = /^\[([^\]\n]{1,200})\]\((\/(?!\/)[^\s)]{0,300})\)$/;

/** One line's inline formatting: bold, italic, code and in-app links. */
export function LinkedText({ text }: { text: string }) {
  return <>{inline(text, "i")}</>;
}

function inline(text: string, keyBase: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const match of text.matchAll(INLINE)) {
    const token = match[0];
    const at = match.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const key = `${keyBase}-${n++}`;
    const link = LINK.exec(token);
    if (link) {
      out.push(
        <Link
          key={key}
          href={link[2]}
          className="font-medium text-primary underline-offset-2 hover:underline"
        >
          {inline(link[1], key)}
        </Link>,
      );
    } else if (token.startsWith("**")) {
      out.push(
        <strong key={key} className="font-semibold">
          {inline(token.slice(2, -2), key)}
        </strong>,
      );
    } else if (token.startsWith("`")) {
      out.push(
        <code key={key} className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">
          {token.slice(1, -1)}
        </code>,
      );
    } else {
      out.push(<em key={key}>{inline(token.slice(1, -1), key)}</em>);
    }
    last = at + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

type Block =
  | { kind: "heading"; text: string }
  | { kind: "paragraph"; lines: string[] }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[]; start: number }
  | { kind: "table"; rows: string[][] }
  | { kind: "rule" };

const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*(\d+)[.)]\s+(.*)$/;
const HEADING = /^\s*#{1,4}\s+(.*)$/;
const TABLE_ROW = /^\s*\|.*\|\s*$/;
const TABLE_RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function cells(line: string): string[] {
  return line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
}

function blocks(text: string): Block[] {
  const out: Block[] = [];
  const push = (block: Block) => out.push(block);
  const lastOf = <K extends Block["kind"]>(kind: K) => {
    const last = out[out.length - 1];
    return last && last.kind === kind ? (last as Extract<Block, { kind: K }>) : null;
  };
  let blank = true;
  for (const line of text.split("\n")) {
    if (!line.trim()) {
      blank = true;
      continue;
    }
    const bullet = BULLET.exec(line);
    const numbered = NUMBERED.exec(line);
    const heading = HEADING.exec(line);
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) {
      push({ kind: "rule" });
    } else if (heading) {
      push({ kind: "heading", text: heading[1] });
    } else if (bullet) {
      const list = lastOf("ul");
      if (list) list.items.push(bullet[1]);
      else push({ kind: "ul", items: [bullet[1]] });
    } else if (numbered) {
      const list = lastOf("ol");
      if (list) list.items.push(numbered[2]);
      else push({ kind: "ol", items: [numbered[2]], start: Number(numbered[1]) || 1 });
    } else if (TABLE_ROW.test(line)) {
      if (TABLE_RULE.test(line)) continue;
      const table = lastOf("table");
      if (table) table.rows.push(cells(line));
      else push({ kind: "table", rows: [cells(line)] });
    } else {
      const paragraph = blank ? null : lastOf("paragraph");
      if (paragraph) paragraph.lines.push(line);
      else push({ kind: "paragraph", lines: [line] });
    }
    blank = false;
  }
  return out;
}

/**
 * An assistant reply, formatted: paragraphs, lists, headings and tables, with
 * bold, italic, code and in-app links inside them.
 */
export function AssistantText({ text }: { text: string }) {
  return (
    <div className="flex flex-col gap-2 break-words text-sm text-foreground">
      {blocks(text).map((block, i) => {
        const key = `b${i}`;
        switch (block.kind) {
          case "heading":
            return (
              <p key={key} className="font-semibold">
                {inline(block.text, key)}
              </p>
            );
          case "rule":
            return <hr key={key} className="border-border" />;
          case "ul":
            return (
              <ul key={key} className="list-disc space-y-0.5 pl-5">
                {block.items.map((item, j) => (
                  <li key={`${key}-${j}`}>{inline(item, `${key}-${j}`)}</li>
                ))}
              </ul>
            );
          case "ol":
            return (
              <ol key={key} start={block.start} className="list-decimal space-y-0.5 pl-5">
                {block.items.map((item, j) => (
                  <li key={`${key}-${j}`}>{inline(item, `${key}-${j}`)}</li>
                ))}
              </ol>
            );
          case "table": {
            const [head, ...body] = block.rows;
            return (
              <div key={key} className="overflow-x-auto">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-border">
                      {head.map((cell, j) => (
                        <th key={j} className="px-2 py-1 text-left font-semibold">
                          {inline(cell, `${key}-h${j}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {body.map((row, r) => (
                      <tr key={r} className="border-b border-border/60 last:border-0">
                        {row.map((cell, j) => (
                          <td key={j} className="px-2 py-1 align-top">
                            {inline(cell, `${key}-${r}-${j}`)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          }
          default:
            return (
              <p key={key}>
                {block.lines.map((line, j) => (
                  <span key={`${key}-${j}`}>
                    {j > 0 && <br />}
                    {inline(line, `${key}-${j}`)}
                  </span>
                ))}
              </p>
            );
        }
      })}
    </div>
  );
}
