"use client";

import { CatalogManager } from "@/components/hr/CatalogManager";
import { createSpecies, deleteSpecies, getSpeciesList, updateSpecies } from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";

export default function SpeciesPage() {
  return (
    <CatalogManager
      title="Species"
      singular="Species"
      queryKey={queryKeys.hr.species()}
      queryFn={getSpeciesList}
      create={createSpecies}
      update={updateSpecies}
      remove={deleteSpecies}
    />
  );
}
