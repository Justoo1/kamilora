"use client";

import { use } from "react";

import { RoundChecklistContent } from "@/app/(dashboard)/veterinary/components/RoundsContent";

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <RoundChecklistContent id={id} />;
}
