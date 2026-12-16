/** @jest-environment node */
import { readdirSync, readFileSync } from "fs";
import { join } from "path";
import ts from "typescript";

/* The page compiler (SWC in Next) drops the leading space of JSX text that
   follows an expression when the text runs onto another line and holds an
   HTML entity: `{name} doesn&apos;t exist` wrapped over two lines rendered
   "Studentdoesn't exist" on every not-found page (found 2026-12-16). Such
   text starts with an explicit {" "} instead. */

const ROOT = join(__dirname, "..", "..");

function sources(dir: string): string[] {
  return readdirSync(join(ROOT, dir), { withFileTypes: true }).flatMap((entry) => {
    const path = `${dir}/${entry.name}`;
    if (entry.isDirectory()) return sources(path);
    return entry.name.endsWith(".tsx") ? [path] : [];
  });
}

function losesSpace(path: string): string[] {
  const src = readFileSync(join(ROOT, path), "utf-8");
  const file = ts.createSourceFile(path, src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    if (ts.isJsxElement(node) || ts.isJsxFragment(node)) {
      node.children.forEach((child, i) => {
        if (i === 0 || !ts.isJsxText(child) || !ts.isJsxExpression(node.children[i - 1])) return;
        const text = child.getFullText();
        if (/^[ \t]+\S/.test(text) && text.includes("\n") && /&(?:[a-zA-Z]+|#\d+);/.test(text)) {
          const { line } = file.getLineAndCharacterOfPosition(child.getStart());
          found.push(`${path}:${line + 1}`);
        }
      });
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  return found;
}

it("no JSX text after an expression loses its leading space", () => {
  const found = [...sources("app"), ...sources("components")].flatMap(losesSpace);
  expect(found).toEqual([]);
});
