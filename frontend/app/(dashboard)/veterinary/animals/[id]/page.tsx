"use client";

import { use } from "react";

import { AnimalHistoryContent } from "@/app/(dashboard)/veterinary/components/AnimalHistoryContent";

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <AnimalHistoryContent id={id} />;
}
