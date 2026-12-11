"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { queryKeys } from "@/lib/query-keys";
import { getFloors, createFloor, updateFloor, deleteFloor } from "@/lib/facility";

import { LookupConfigContent } from "../../components/LookupConfigContent";

export default function FloorsConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <LookupConfigContent
        title="Floors"
        entityLabel="Floor"
        queryKey={queryKeys.facility.floors()}
        fetchList={(q) => getFloors(false, q)}
        create={(data) => createFloor(data as { name: string; sequence?: number })}
        update={(id, data) => updateFloor(id, data)}
        remove={deleteFloor}
        fields={[
          { key: "name", label: "Name", type: "text", required: true, maxLength: 255 },
          {
            key: "sequence",
            label: "Sequence",
            type: "number",
            required: true,
            step: "1",
            min: 0,
            max: 1_000_000,
            defaultValue: "10",
          },
        ]}
        extraColumns={[
          {
            key: "sequence",
            label: "Sequence",
            align: "right",
            render: (item) => item.sequence,
            sortValue: (item) => item.sequence,
          },
        ]}
      />
    </PermissionGate>
  );
}
