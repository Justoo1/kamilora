"use client";

import {
  createVaccine,
  deleteVaccine,
  getVaccines,
  updateVaccine,
} from "@/lib/test-management";
import { CatalogueScreen } from "./CatalogueScreen";

export function VaccinesContent({ embedded }: { embedded?: boolean }) {
  return (
    <CatalogueScreen
      embedded={embedded}
      title="Vaccines"
      hint="What an animal is vaccinated with: Rabies, Distemper/Parvo, Bordetella."
      singular="Vaccine"
      list={() => getVaccines(true)}
      create={createVaccine}
      update={updateVaccine}
      remove={deleteVaccine}
    />
  );
}
