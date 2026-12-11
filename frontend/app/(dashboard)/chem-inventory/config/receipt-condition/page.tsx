import { ChemLookupListPage } from "@/components/chem-inventory/ChemLookupListPage";

export default function ReceiptConditionPage() {
  return (
    <ChemLookupListPage
      kind="receipt_condition"
      title="Receipt Condition"
      description="The condition a chemical was in when it was received."
    />
  );
}
