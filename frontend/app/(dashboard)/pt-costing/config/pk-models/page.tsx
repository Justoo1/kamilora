"use client";

import { PtMetricListPage } from "@/components/pt-costing/PtMetricListPage";
import { queryKeys } from "@/lib/query-keys";
import {
  bulkDeletePkModels,
  createPkModel,
  deletePkModel,
  fetchPkModels,
  updatePkModel,
  type PkListValue,
} from "@/lib/pt-costing";

export default function PkModelsPage() {
  return (
    <PtMetricListPage<PkListValue>
      title="PK Models"
      description="Per-animal cost rows for the Pharmacokinetics Cost Detail tab's Model table."
      fields={[{ key: "cost", label: "Cost" }]}
      queryKey={queryKeys.ptCosting.pkModels()}
      fetchAll={fetchPkModels}
      createValue={(data) => createPkModel(data as never)}
      updateValue={(id, data) => updatePkModel(id, data as never)}
      removeValue={deletePkModel}
      bulkDeleteValues={bulkDeletePkModels}
    />
  );
}
