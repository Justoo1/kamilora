"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { TaskTypeConfigContent } from "../../components/TaskTypeConfigContent";

export default function TaskTypesConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <TaskTypeConfigContent />
    </PermissionGate>
  );
}
