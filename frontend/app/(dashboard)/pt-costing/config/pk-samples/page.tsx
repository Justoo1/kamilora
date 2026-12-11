"use client";

import { PtMetricListPage } from "@/components/pt-costing/PtMetricListPage";
import { queryKeys } from "@/lib/query-keys";
import {
  bulkDeletePkSamples,
  createPkSample,
  deletePkSample,
  fetchPkSamples,
  updatePkSample,
  type PkSample,
} from "@/lib/pt-costing";

export default function PkSamplesPage() {
  return (
    <PtMetricListPage<PkSample>
      title="PK Samples"
      description="Hours-per-sample rows, defaulted onto a Cost Detail Sample line and editable there."
      fields={[{ key: "time", label: "Sample Time (hrs)" }]}
      queryKey={queryKeys.ptCosting.pkSamples()}
      fetchAll={fetchPkSamples}
      createValue={(data) => createPkSample(data as never)}
      updateValue={(id, data) => updatePkSample(id, data as never)}
      removeValue={deletePkSample}
      bulkDeleteValues={bulkDeletePkSamples}
    />
  );
}
