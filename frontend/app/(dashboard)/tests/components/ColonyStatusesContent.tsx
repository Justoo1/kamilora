"use client";

import {
  createColonyStatus,
  deleteColonyStatus,
  getColonyStatuses,
  updateColonyStatus,
} from "@/lib/test-management";
import { CatalogueScreen } from "./CatalogueScreen";

export function ColonyStatusesContent({ embedded }: { embedded?: boolean }) {
  return (
    <CatalogueScreen
      embedded={embedded}
      title="Colony Statuses"
      hint="What an animal is kept for: Breeder, Stock, Stud, Reserved."
      singular="Status"
      list={() => getColonyStatuses(true)}
      create={createColonyStatus}
      update={updateColonyStatus}
      remove={deleteColonyStatus}
    />
  );
}
