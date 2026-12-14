import { StatusPill } from "@/components/erp";
import { BUDGET_STATE_LABELS, type BudgetState } from "@/lib/budgets";

const TONES: Record<BudgetState, "neutral" | "good" | "warn"> = {
  draft: "neutral",
  approved: "good",
  cancelled: "warn",
};

export function BudgetStateBadge({ state }: { state: BudgetState }) {
  return <StatusPill tone={TONES[state]}>{BUDGET_STATE_LABELS[state]}</StatusPill>;
}
