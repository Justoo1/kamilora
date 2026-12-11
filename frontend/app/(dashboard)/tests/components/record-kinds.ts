import type { Kind } from "./RecordsTab";

/*
  An animal's health records: the fourteen kinds that are entered in
  Veterinary Care and read, as one Veterinary Care tab, on the animal's page
  here (user feedback, 2026-11-18). `id` is the record tab that shows a kind;
  `path` is the name both modules' APIs use for it.
*/
export type RecordKind = { id: Kind | "physicals"; path: string; label: string };

export const RECORD_KINDS: RecordKind[] = [
  { id: "temperatures", path: "temperatures", label: "Body Temperature" },
  { id: "blood", path: "blood-work", label: "Blood Collection" },
  { id: "wormings", path: "wormings", label: "Worming" },
  { id: "vaccinations", path: "vaccinations", label: "Vaccinations" },
  { id: "tbTests", path: "tb-tests", label: "TB Testing" },
  { id: "fecal", path: "fecal-tests", label: "Fecal" },
  { id: "procedures", path: "procedures", label: "Procedures" },
  { id: "supplementations", path: "supplementations", label: "Supplementation" },
  { id: "vetTreatments", path: "veterinary-treatments", label: "Veterinary Treatment" },
  { id: "notableEvents", path: "notable-events", label: "Notable Events" },
  { id: "births", path: "birth-records", label: "Birth Records" },
  { id: "cageMovements", path: "cage-movements", label: "Cage Movements" },
  { id: "physicals", path: "physical-exams", label: "Physical" },
  { id: "dental", path: "dental-records", label: "Dental" },
];

/** The kinds to offer, given the API names the server offers for the animal.
 *  Every kind until the answer is in, or if it cannot be had: a type shown
 *  that takes no record is refused by the server, one hidden is lost. */
export function offeredKinds(offered: string[] | undefined): RecordKind[] {
  if (!offered) return RECORD_KINDS;
  const kinds = RECORD_KINDS.filter((k) => offered.includes(k.path));
  return kinds.length > 0 ? kinds : RECORD_KINDS;
}
