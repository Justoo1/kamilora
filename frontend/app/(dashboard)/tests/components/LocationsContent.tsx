"use client";

import { createLocation, deleteLocation, getLocations, updateLocation } from "@/lib/test-management";
import { CatalogueScreen } from "./CatalogueScreen";

export function LocationsContent({ embedded }: { embedded?: boolean }) {
  return (
    <CatalogueScreen
      embedded={embedded}
      title="Locations"
      hint="Cages, racks, pens and runs. Also added from the animal form."
      singular="Location"
      withNotes
      list={() => getLocations(true)}
      create={createLocation}
      update={updateLocation}
      remove={deleteLocation}
    />
  );
}
