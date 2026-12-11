import { ReferenceValueListPage } from "@/components/substance-tracker/ReferenceValueListPage";

export default function StorageLocationPage() {
  return (
    <ReferenceValueListPage
      domain="storage_location"
      title="Storage Location"
      description="Manage where substances are shelved"
    />
  );
}
