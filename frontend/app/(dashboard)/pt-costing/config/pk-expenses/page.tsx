"use client";

import { PtMetricListPage } from "@/components/pt-costing/PtMetricListPage";
import { queryKeys } from "@/lib/query-keys";
import {
  bulkDeletePkExpenses,
  createPkExpense,
  deletePkExpense,
  fetchPkExpenses,
  updatePkExpense,
  type PkListValue,
} from "@/lib/pt-costing";

export default function PkExpensesPage() {
  return (
    <PtMetricListPage<PkListValue>
      title="PK Expenses"
      description="Flat cost rows for the Pharmacokinetics Cost Detail tab's Expense table."
      fields={[{ key: "cost", label: "Cost" }]}
      queryKey={queryKeys.ptCosting.pkExpenses()}
      fetchAll={fetchPkExpenses}
      createValue={(data) => createPkExpense(data as never)}
      updateValue={(id, data) => updatePkExpense(id, data as never)}
      removeValue={deletePkExpense}
      bulkDeleteValues={bulkDeletePkExpenses}
    />
  );
}
