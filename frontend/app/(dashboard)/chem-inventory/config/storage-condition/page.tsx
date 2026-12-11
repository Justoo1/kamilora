import { ChemLookupListPage } from "@/components/chem-inventory/ChemLookupListPage";

export default function StorageConditionPage() {
  return (
    <ChemLookupListPage
      kind="storage_condition"
      title="Storage Condition"
      description="The condition a chemical must be kept under, e.g. refrigerated or ambient."
    />
  );
}
