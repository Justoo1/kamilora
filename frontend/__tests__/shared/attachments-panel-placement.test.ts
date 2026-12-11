/** @jest-environment node */
import { readdirSync, readFileSync } from "fs";
import { join, relative } from "path";

/* The record Attachments panel had been dropped under the Audit Trail on
   every detail page. Some of those forms attach files themselves, and staff
   could not tell which to use (Nii, 2026-11-19), so it was taken off all of
   them. It stays where it is the record's one place for files: the Test
   System's Attachments tab, the Supply request's section, (2026-11-22)
   Substance Tracker's own Attachments tab on the substance page, and
   (2026-11-26) the Deviation and CAPA pages, where the Odoo import files every
   attached file. A page that
   needs it is added here on purpose. */
const ALLOWED = [
  "app/(dashboard)/deviation_tracker/components/CapaDetailContent.tsx",
  "app/(dashboard)/deviation_tracker/components/DeviationDetailContent.tsx",
  "app/(dashboard)/substance-tracker/substances/[id]/page.tsx",
  "app/(dashboard)/supply/components/RequestDetailContent.tsx",
  "app/(dashboard)/tests/components/TestSystemDetailContent.tsx",
];

const ROOT = join(__dirname, "..", "..");

function sources(dir: string): string[] {
  return readdirSync(join(ROOT, dir), { withFileTypes: true }).flatMap((entry) => {
    const path = `${dir}/${entry.name}`;
    if (entry.isDirectory()) return sources(path);
    return /\.tsx?$/.test(entry.name) ? [path] : [];
  });
}

it("the record Attachments panel is only on the pages that keep their files in it", () => {
  const users = [...sources("app"), ...sources("components")]
    .filter((path) =>
      readFileSync(join(ROOT, path), "utf-8").includes(
        'from "@/components/shared/Attachments/Attachments"',
      ),
    )
    .map((path) => relative(ROOT, join(ROOT, path)).replace(/\\/g, "/"))
    .sort();

  expect(users).toEqual(ALLOWED);
});
