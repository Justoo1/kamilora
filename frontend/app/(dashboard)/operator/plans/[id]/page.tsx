"use client";

import { use } from "react";
import { useQuery } from "@tanstack/react-query";

import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { PlanForm } from "@/components/tenants/PlanForm";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { getPlan } from "@/lib/tenants";

export default function PlanPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.tenants.plans.detail(id),
    queryFn: () => getPlan(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  if (isNotFound(error)) {
    return <RecordNotFound listHref="/operator/plans" listLabel="Plans" what="plan" />;
  }
  if (isLoading || !data) {
    return (
      <div className="p-6 text-sm text-muted-foreground">
        {error ? formErrorFrom(error, "Couldn't load the plan.") : "Loading…"}
      </div>
    );
  }
  // Keyed so a different plan starts a fresh form.
  return <PlanForm key={data.id} plan={data} />;
}
