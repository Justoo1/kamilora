import { ReferenceValueListPage } from "@/components/substance-tracker/ReferenceValueListPage";

export default function StorageConditionPage() {
  return (
    <ReferenceValueListPage
      domain="storage_condition"
      title="Storage Condition"
      description="Manage storage conditions substances can be kept under"
    />
  );
}
