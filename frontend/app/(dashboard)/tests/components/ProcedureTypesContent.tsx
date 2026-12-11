"use client";

import {
  createProcedureType,
  deleteProcedureType,
  getProcedureTypes,
  updateProcedureType,
} from "@/lib/test-management";
import { CatalogueScreen } from "./CatalogueScreen";

export function ProcedureTypesContent({ embedded }: { embedded?: boolean }) {
  return (
    <CatalogueScreen
      embedded={embedded}
      title="Procedure Types"
      hint="What is done to an animal: Microchip check, Blood draw, Nail trim."
      singular="Procedure type"
      list={() => getProcedureTypes(true)}
      create={createProcedureType}
      update={updateProcedureType}
      remove={deleteProcedureType}
    />
  );
}
