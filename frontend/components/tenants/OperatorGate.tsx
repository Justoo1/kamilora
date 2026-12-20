"use client";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAuth } from "@/context/auth-context";

/** The operator console's pages, for operators only (the server refuses
 *  everyone else with 403 on `/tenants/operator/*`). */
export function OperatorGate({ children }: { children: React.ReactNode }) {
  const { state } = useAuth();
  if (state.status !== "authenticated") return null;
  if (!state.user.is_operator) {
    return (
      <AccessDenied
        title="Operators only"
        message="The operator console is for the people who run this server."
      />
    );
  }
  return <>{children}</>;
}
