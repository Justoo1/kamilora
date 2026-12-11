import { ReferenceValueListPage } from "@/components/substance-tracker/ReferenceValueListPage";

/**
 * Restricted to the Controlled Substance Manager role, not the ordinary
 * `configure` permission every other pick-list here uses — the legacy
 * module's own "Super User" restriction on this one list, now enforced on
 * both the backend's reference-value endpoints and this page.
 */
export default function ControlledSubstanceNamesPage() {
  return (
    <ReferenceValueListPage
      domain="controlled_substance_name"
      title="Controlled Substance Name"
      description="The curated list a controlled substance picks its name from, so every DEA log entry reads the same"
      requiredAction="manage_controlled"
    />
  );
}
