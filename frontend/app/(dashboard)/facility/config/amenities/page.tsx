"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { queryKeys } from "@/lib/query-keys";
import { getAmenities, createAmenity, updateAmenity, deleteAmenity } from "@/lib/facility";

import { LookupConfigContent } from "../../components/LookupConfigContent";

export default function AmenitiesConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <LookupConfigContent
        title="Amenities"
        entityLabel="Amenity"
        queryKey={queryKeys.facility.amenities()}
        fetchList={(q) => getAmenities(false, q)}
        create={(data) => createAmenity(data as { name: string })}
        update={(id, data) => updateAmenity(id, data)}
        remove={deleteAmenity}
        fields={[
          { key: "name", label: "Name", type: "text", required: true, maxLength: 255 },
          { key: "description", label: "Description", type: "textarea" },
        ]}
      />
    </PermissionGate>
  );
}
