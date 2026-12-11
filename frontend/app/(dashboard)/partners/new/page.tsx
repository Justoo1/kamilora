import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PartnerFormContent } from "../components/PartnerFormContent";

export default async function NewPartnerPage({
  searchParams,
}: {
  searchParams: Promise<{ parent_id?: string; type?: string }>;
}) {
  const { parent_id, type } = await searchParams;
  return (
    <PermissionGate appId="partners" action="create" fallback={<AccessDenied />}>
      <PartnerFormContent
        mode="create"
        initialParentId={parent_id}
        initialType={type === "individual" ? "individual" : undefined}
      />
    </PermissionGate>
  );
}
