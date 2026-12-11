import { ReferenceValueListPage } from "@/components/substance-tracker/ReferenceValueListPage";

export default function ContainerPage() {
  return (
    <ReferenceValueListPage
      domain="container"
      title="Container"
      description="Manage the container types a substance is received in"
      showValueDescription
    />
  );
}
