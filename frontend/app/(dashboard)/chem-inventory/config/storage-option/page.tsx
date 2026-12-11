import { ChemLookupListPage } from "@/components/chem-inventory/ChemLookupListPage";

export default function StorageOptionPage() {
  return (
    <ChemLookupListPage
      kind="storage_option"
      title="Storage Option"
      description="Storage attributes a chemical can carry — a chemical can hold more than one."
    />
  );
}
