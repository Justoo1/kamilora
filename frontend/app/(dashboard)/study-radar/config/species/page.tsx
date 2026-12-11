import { ReferenceValueListPage } from "@/components/study-radar/ReferenceValueListPage";

export default function SpeciesPage() {
  return (
    <ReferenceValueListPage
      domain="species"
      title="Species"
      description="Manage species used in studies"
      extraField={{ key: "common_name", label: "Common Name" }}
    />
  );
}
