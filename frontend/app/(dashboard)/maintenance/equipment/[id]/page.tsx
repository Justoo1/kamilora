"use client";

import { use } from "react";
import { EquipmentDetailPage } from "@/components/maintenance/EquipmentDetailPage";

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <EquipmentDetailPage id={id} />;
}
