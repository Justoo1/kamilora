import { PermissionGate } from "@/components/shared/PermissionGate";
import { DeviationForm } from "../../components/DeviationForm";

export default function NewDeviationPage() {
  return (
    <PermissionGate appId="deviation_tracker" action="deviation_report">
      <DeviationForm />
    </PermissionGate>
  );
}
