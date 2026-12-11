"use client";

import { cn } from "@/lib/utils";

/*
  The tab strip of the legacy Odoo page the staff use today, with the users'
  changes applied (the users' update list, 2026-09-14):

  Since 2026-11-18 the record tabs are one, Veterinary Care (user feedback):
  the records are entered in the Veterinary Care module and read here. What
  follows is how the tabs were arranged before, kept for the order the
  Veterinary Care tab still lists them in.

  - Notable Events moves to straight after Veterinary Treatment.
  - Implant is removed. Since 2026-11-08 it is gone from Kamilora altogether:
    no records, no table, no API (Nii).
  - Vaccinations is shown again (Nii, 2026-10-06). The spec never named
    the tab — it dropped the vaccine due-date *report* — and the live build
    lost it only by relabelling its vaccine tables into Worming and TB
    Testing. It sits with the other preventive care, after Worming.

  Study Records leads, as it does in Odoo: what the animal has been used for is
  the context everything else is read against.

  Attachments comes last: the files on the animal, among them the ones
  Odoo's paperclip held (Nii, 2026-11-13).

  Shared by the animal's page and the create form, so a new animal is entered
  on the same two-section page it is read on.
*/
export const ANIMAL_TABS = [
  { id: "studies", label: "Study Records" },
  { id: "weights", label: "Weight" },
  // Body temperature to dental, fourteen tabs until 2026-11-18: now entered
  // in Veterinary Care and read here in one (VeterinaryCareTab).
  { id: "vetCare", label: "Veterinary Care" },
  { id: "comments", label: "Comments" },
  { id: "attachments", label: "Attachments" },
] as const;

export type AnimalTabId = (typeof ANIMAL_TABS)[number]["id"];

/** A new animal has no veterinary record yet: that is entered in Veterinary
 *  Care once the animal exists. */
export const NEW_ANIMAL_TABS = ANIMAL_TABS.filter((t) => t.id !== "vetCare");

export type NewAnimalTabId = Exclude<AnimalTabId, "vetCare">;

export function AnimalTabStrip<T extends AnimalTabId = AnimalTabId>({
  active,
  onSelect,
  tabs = ANIMAL_TABS as unknown as readonly { id: T; label: string }[],
}: {
  active: T;
  onSelect: (id: T) => void;
  /** The create page leaves Veterinary Care out. */
  tabs?: readonly { id: T; label: string }[];
}) {
  return (
    <div
      role="tablist"
      aria-label="Record tabs"
      className="mb-4 flex flex-wrap gap-1 border-b border-border"
    >
      {tabs.map((t) => (
        <button
          key={t.id}
          type="button"
          role="tab"
          aria-selected={active === t.id}
          onClick={() => onSelect(t.id)}
          className={cn(
            "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
            active === t.id
              ? "border-primary text-foreground"
              : "border-transparent text-muted-foreground hover:text-foreground",
          )}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}
