import { ReferenceValueListPage } from "@/components/substance-tracker/ReferenceValueListPage";

export default function StorageOptionPage() {
  return (
    <ReferenceValueListPage
      domain="storage_option"
      title="Storage Option"
      description="Manage the storage options a substance can carry (a set, not exclusive)"
    />
  );
}
