"use client";

import { use } from "react";

import { CaseDetailContent } from "@/app/(dashboard)/veterinary/components/CaseDetailContent";

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <CaseDetailContent id={id} />;
}
