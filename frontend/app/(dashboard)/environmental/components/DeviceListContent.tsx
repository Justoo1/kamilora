"use client";

/**
 * Device register.
 *
 * Carries pagination and bulk delete, as every list page in this app must. No
 * shared bulk-actions component exists yet, so the selection-set shape is
 * copied from `substance-tracker/substances/page.tsx`.
 *
 * The sync column is the part that did not exist before: the legacy had no way
 * to tell a working logger from a dead one, because a flat line and a silent
 * logger drew identically. It shows `device.health`, derived on the server by
 * the same function the dashboard counts with, so the two always agree.
 *
 * Search (`q`) and click-a-heading sort (`sort`/`dir`) live in the URL with
 * the other filters, so a filtered, sorted view is a shareable link.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordList } from "@/lib/record-pager";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  DEVICE_PAGER_SCOPE,
  DEVICE_STATUS_LABELS,
  DEVICE_VENDOR_LABELS,
  POLL_STATUS_LABELS,
  bulkDeleteDevices,
  deviceStateLabel,
  deviceStateTone,
  fetchDevices,
  relativeAge,
  type Device,
  type DeviceStatus,
  type DeviceVendor,
} from "@/lib/environmental";

const FILTER_DEFAULTS = {
  q: "",
  status: "" as DeviceStatus | "",
  vendor: "" as DeviceVendor | "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

function SyncPill({ device }: { device: Device }) {
  const failing =
    device.health === "failing" && device.last_poll_status
      ? POLL_STATUS_LABELS[device.last_poll_status]
      : null;
  return (
    <StatusPill tone={deviceStateTone(device)}>
      {failing ? `${deviceStateLabel(device)}: ${failing}` : deviceStateLabel(device)}
    </StatusPill>
  );
}

function DeviceListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);

  const params = {
    q: filters.q.trim() || undefined,
    status: filters.status || undefined,
    vendor: filters.vendor || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching } = useQuery({
    queryKey: queryKeys.environmental.devices.list(params),
    queryFn: () => fetchDevices(params),
  });

  const rows = data?.items ?? [];

  // Saves this page and the register's query, so the device page's ‹ › step
  // through the register in this order, loading further pages as needed.
  const openDevice = (deviceId: string) => {
    const { page, size, ...query } = params;
    rememberRecordList(
      DEVICE_PAGER_SCOPE,
      { total: data?.total ?? rows.length, pageSize: size, pages: { [data?.page ?? page]: rows.map((d) => d.id) }, query },
      deviceId,
    );
  };

  const allOnPageSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));

  const toggleAll = () => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) rows.forEach((r) => next.delete(r.id));
      else rows.forEach((r) => next.add(r.id));
      return next;
    });
  };

  const toggleOne = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  /** Selection is reset whenever the result set changes underneath it — a
   *  selection that survives a filter change would delete rows the reader can
   *  no longer see. */
  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };

  const onSort = (field: string) =>
    changeFilters({ ...nextSort(sortState, field), page: 1 });

  const deleteMutation = useMutation({
    mutationFn: () => bulkDeleteDevices([...selected]),
    onSuccess: () => {
      setSelected(new Set());
      setConfirmOpen(false);
      queryClient.invalidateQueries({
        queryKey: queryKeys.environmental.devices.all(),
      });
      queryClient.invalidateQueries({
        queryKey: queryKeys.environmental.dashboard(),
      });
    },
  });

  return (
    <>
      <ListPage
        title="Devices"
        crumbs={[{ label: "Environmental", href: "/environmental" }]}
        actions={
          <div className="flex items-center gap-2">
            {selected.size > 0 && (
              <PermissionGate appId="environmental" action="delete">
                <GhostButton onClick={() => setConfirmOpen(true)}>
                  Delete ({selected.size})
                </GhostButton>
              </PermissionGate>
            )}
            <PermissionGate appId="environmental" action="configure">
              <Link href="/environmental/devices/new">
                <PrimaryButton>New Device</PrimaryButton>
              </Link>
            </PermissionGate>
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search serial, label, room…"
              aria-label="Search devices"
              maxLength={200}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <FilterSelect
              value={filters.status}
              onChange={(e) =>
                changeFilters({ status: e.target.value as DeviceStatus, page: 1 })
              }
              aria-label="Status"
            >
              <option value="">All statuses</option>
              {(Object.keys(DEVICE_STATUS_LABELS) as DeviceStatus[]).map((s) => (
                <option key={s} value={s}>
                  {DEVICE_STATUS_LABELS[s]}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect
              value={filters.vendor}
              onChange={(e) =>
                changeFilters({ vendor: e.target.value as DeviceVendor, page: 1 })
              }
              aria-label="Vendor"
            >
              <option value="">All vendors</option>
              {(Object.keys(DEVICE_VENDOR_LABELS) as DeviceVendor[]).map((v) => (
                <option key={v} value={v}>
                  {DEVICE_VENDOR_LABELS[v]}
                </option>
              ))}
            </FilterSelect>
          </>
        }
        footer={
          data ? (
            <Pager
              page={data.page}
              pages={data.pages}
              size={data.size}
              total={data.total}
              onPage={(page) => changeFilters({ page })}
              busy={isFetching}
              noun="devices"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        <ListTable
          minWidth="min-w-[960px]"
          head={
            <>
              <Th className="w-10">
                <input
                  type="checkbox"
                  checked={allOnPageSelected}
                  onChange={toggleAll}
                  aria-label="Select all on this page"
                  className="size-3.5 cursor-pointer"
                />
              </Th>
              <SortableTh field="serial_number" state={sortState} onSort={onSort}>
                Serial
              </SortableTh>
              <SortableTh field="room" state={sortState} onSort={onSort}>
                Room
              </SortableTh>
              <SortableTh field="label" state={sortState} onSort={onSort}>
                Label
              </SortableTh>
              <SortableTh field="vendor" state={sortState} onSort={onSort}>
                Vendor
              </SortableTh>
              <SortableTh field="status" state={sortState} onSort={onSort}>
                Sync
              </SortableTh>
              <SortableTh
                field="last_reading"
                state={sortState}
                onSort={onSort}
                align="right"
              >
                Last reading
              </SortableTh>
            </>
          }
        >
          {rows.map((device) => (
            <Tr key={device.id} highlight={selected.has(device.id)}>
              <Td>
                <input
                  type="checkbox"
                  checked={selected.has(device.id)}
                  onChange={() => toggleOne(device.id)}
                  onClick={(e) => e.stopPropagation()}
                  aria-label={`Select ${device.serial_number}`}
                  className="size-3.5 cursor-pointer"
                />
              </Td>
              <Td>
                <Link
                  href={`/environmental/devices/${device.id}`}
                  onClick={() => openDevice(device.id)}
                  className="font-mono text-primary underline-offset-2 hover:underline"
                >
                  {device.serial_number}
                </Link>
              </Td>
              <Td className="max-w-[16rem] truncate" title={device.room_name ?? undefined}>
                {device.room_name ?? <span className="text-muted-foreground">Unassigned</span>}
              </Td>
              <Td className="max-w-[16rem] truncate" title={device.label ?? undefined}>
                {device.label ?? <span className="text-muted-foreground">No label</span>}
              </Td>
              <Td>{DEVICE_VENDOR_LABELS[device.vendor]}</Td>
              <Td>
                <SyncPill device={device} />
              </Td>
              <Td
                align="right"
                className="tabular-nums"
                title={device.watermark_at ? formatDateTime(device.watermark_at) : undefined}
              >
                {relativeAge(device.watermark_at)}
              </Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={7} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading devices…"
                    : filters.q || filters.status || filters.vendor
                      ? "No devices match these filters."
                      : "No devices yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} device${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            This permanently removes {selected.size === 1 ? "the device" : "these devices"}.
            A logger that has recorded readings or raised alarms can&apos;t be
            deleted — that history is GLP evidence.
            <br />
            <br />
            To stop polling a logger and keep its history, set its status to{" "}
            <strong>Retired</strong> instead.
          </>
        }
        confirmLabel="Delete permanently"
        destructive
        pending={deleteMutation.isPending}
        // The ApiError itself: ConfirmDialog prints its message, which for a
        // 409 names the records in use and what to do instead.
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => {
          deleteMutation.reset();
          setConfirmOpen(false);
        }}
      />
    </>
  );
}

export function DeviceListContent() {
  return (
    <PermissionGate appId="environmental" action="read" fallback={<AccessDenied />}>
      <DeviceListInner />
    </PermissionGate>
  );
}
