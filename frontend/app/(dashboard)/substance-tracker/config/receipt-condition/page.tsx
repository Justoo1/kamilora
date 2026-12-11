import { ReferenceValueListPage } from "@/components/substance-tracker/ReferenceValueListPage";

export default function ReceiptConditionPage() {
  return (
    <ReferenceValueListPage
      domain="receipt_condition"
      title="Receipt Condition"
      description="Manage the condition a substance is recorded as arriving in"
    />
  );
}
