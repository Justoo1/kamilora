"use client";

import { PtMetricListPage } from "@/components/pt-costing/PtMetricListPage";
import { queryKeys } from "@/lib/query-keys";
import {
  bulkDeletePkProductions,
  createPkProduction,
  deletePkProduction,
  fetchPkProductions,
  updatePkProduction,
  type PkProduction,
} from "@/lib/pt-costing";

export default function PkProductionsPage() {
  return (
    <PtMetricListPage<PkProduction>
      title="PK Productions"
      description="Labour-rate/estimated-hours rows for the Pharmacokinetics Cost Detail tab's Production table."
      fields={[
        { key: "labor_rate", label: "Labor Rate" },
        { key: "est_hours", label: "Est. Hours" },
      ]}
      queryKey={queryKeys.ptCosting.pkProductions()}
      fetchAll={fetchPkProductions}
      createValue={(data) => createPkProduction(data as never)}
      updateValue={(id, data) => updatePkProduction(id, data as never)}
      removeValue={deletePkProduction}
      bulkDeleteValues={bulkDeletePkProductions}
    />
  );
}
