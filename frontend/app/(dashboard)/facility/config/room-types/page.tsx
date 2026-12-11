"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { queryKeys } from "@/lib/query-keys";
import { getRoomTypes, createRoomType, updateRoomType, deleteRoomType } from "@/lib/facility";

import { useMoney } from "../../components/ListControls";
import { LookupConfigContent } from "../../components/LookupConfigContent";

export default function RoomTypesConfigPage() {
  const money = useMoney();
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <LookupConfigContent
        title="Room Types"
        entityLabel="Room Type"
        queryKey={queryKeys.facility.roomTypes()}
        fetchList={(q) => getRoomTypes(false, q)}
        create={(data) => createRoomType(data as { name: string })}
        update={(id, data) => updateRoomType(id, data)}
        remove={deleteRoomType}
        fields={[
          { key: "name", label: "Name", type: "text", required: true, maxLength: 255 },
          { key: "description", label: "Description", type: "textarea" },
          {
            key: "default_rate",
            label: "Default Rate",
            type: "number",
            step: "0.01",
            min: 0,
            max: 9_999_999_999.99,
          },
        ]}
        extraColumns={[
          {
            key: "default_rate",
            label: "Default Rate",
            align: "right",
            render: (item) => money(item.default_rate),
            sortValue: (item) => (item.default_rate == null ? null : Number(item.default_rate)),
          },
        ]}
      />
    </PermissionGate>
  );
}
