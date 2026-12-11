import { Suspense } from "react";
import { ConfigurationContent } from "../components/ConfigurationContent";

export default function TestManagementConfigurationPage() {
  return (
    <Suspense>
      <ConfigurationContent />
    </Suspense>
  );
}
