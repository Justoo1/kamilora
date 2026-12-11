"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { queryKeys } from "@/lib/query-keys";
import {
  getFacilityServices,
  createFacilityService,
  updateFacilityService,
  deleteFacilityService,
} from "@/lib/facility";

import { useMoney } from "../../components/ListControls";
import { LookupConfigContent } from "../../components/LookupConfigContent";

export default function ServicesConfigPage() {
  const money = useMoney();
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <LookupConfigContent
        title="Services"
        entityLabel="Service"
        queryKey={queryKeys.facility.services()}
        fetchList={(q) => getFacilityServices(false, q)}
        create={(data) => createFacilityService(data as { name: string })}
        update={(id, data) => updateFacilityService(id, data)}
        remove={deleteFacilityService}
        fields={[
          { key: "name", label: "Name", type: "text", required: true, maxLength: 255 },
          { key: "description", label: "Description", type: "textarea" },
          { key: "price", label: "Price", type: "number", step: "0.01", min: 0, max: 9_999_999_999.99 },
          { key: "unit", label: "Unit (e.g. per day)", type: "text", maxLength: 32 },
        ]}
        extraColumns={[
          {
            key: "price",
            label: "Price",
            align: "right",
            render: (item) => money(item.price),
            sortValue: (item) => (item.price == null ? null : Number(item.price)),
          },
          {
            key: "unit",
            label: "Unit",
            render: (item) => item.unit || "—",
            sortValue: (item) => item.unit,
          },
        ]}
      />
    </PermissionGate>
  );
}
