import { apiClient } from "@/lib/api-client";
import type { ConflictInfo, RecurrenceUpdateMode } from "@/lib/calendar";
import type { FetchRecordPage } from "@/lib/record-pager";

// ── Shared ────────────────────────────────────────────────────────────────

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

/** Upper bounds for facility number fields — mirrors the backend's
 * MAX_COUNT / MAX_MINUTES / MAX_TIME_POINT in facility/schemas.py, so a form
 * can flag an over-large value next to the field instead of round-tripping a
 * 422. */
export const FACILITY_LIMITS = {
  count: 100_000,
  minutes: 7 * 24 * 60,
  timePoint: 10_000,
} as const;

/** Inline message for a number input, or null when it's acceptable. An empty
 * value is left to the form's own required-field check. */
export function numberFieldError(
  raw: string,
  { min, max }: { min: number; max: number },
): string | null {
  if (raw.trim() === "") return null;
  const n = Number(raw);
  if (!Number.isFinite(n) || !Number.isInteger(n)) return "Must be a whole number.";
  if (n < min) return `Must be at least ${min.toLocaleString()}.`;
  if (n > max) return `Must be ${max.toLocaleString()} or less.`;
  return null;
}

export type ReservationState = "draft" | "tentative" | "confirm" | "done" | "cancel";

/** Display labels — the stored values are Odoo's selection keys ("confirm",
 * "cancel"), which read as verbs, not states. */
export const RESERVATION_STATE_LABELS: Record<ReservationState, string> = {
  draft: "Draft",
  tentative: "Tentative",
  confirm: "Confirmed",
  done: "Done",
  cancel: "Cancelled",
};
export type RoomStatus = "available" | "occupied" | "maintenance";

export const ROOM_STATUS_LABELS: Record<RoomStatus, string> = {
  available: "Available",
  occupied: "Occupied",
  maintenance: "Maintenance",
};

/** Text-column lengths, mirroring facility/models.py (CB-10). */
export const FACILITY_TEXT_LIMITS = {
  name: 255,
  serviceUnit: 32,
  studyNumber: 64,
  person: 255,
} as const;

/** `?include_inactive=…&q=…` for the config list endpoints. */
function configListQuery(includeInactive: boolean, q?: string): string {
  const qs = new URLSearchParams();
  if (includeInactive) qs.set("include_inactive", "true");
  if (q && q.trim()) qs.set("q", q.trim());
  const query = qs.toString();
  return query ? `?${query}` : "";
}
export type StudyType = "in_life" | "histo";
export type LineState = "unassigned" | "tentative" | "assigned";

export const STUDY_TYPE_LABELS: Record<StudyType, string> = {
  in_life: "In-Life",
  histo: "Histo",
};

export const LINE_STATE_LABELS: Record<LineState, string> = {
  unassigned: "Unassigned",
  tentative: "Tentative",
  assigned: "Assigned",
};

export interface FacilityReservationSummary {
  id: string;
  reservation_no: string;
  partner_name: string;
  room_names: string[];
  study_number: string | null;
  state: ReservationState;
  checkin_date: string;
  checkout_date: string;
  species_id: string | null;
  species_name: string | null;
  study_reference_id: string | null;
  study_title: string | null;
  no_of_test_systems: number;
  study_director: string | null;
  coordinator: string | null;
  lead_technician: string | null;
  /** Populated only when both `roomId` and `date` are passed to
   * getReservationSummary — "occupancy" is meaningless without both. */
  occupancy_date: string | null;
  occupancy_count: number | null;
  occupancy_capacity: number | null;
  /** Test systems other reservations hold in the same room that day. */
  occupancy_others: number | null;
  /** Places still free in the room that day, after every booking. */
  occupancy_remaining: number | null;
  /** What set occupancy_capacity — e.g. "Dog capacity" or "room default". */
  occupancy_capacity_basis: string | null;
}

export interface FacilityTaskSummary {
  id: string;
  task_type_name: string;
  room_name: string;
  reservation_no: string;
  scheduled_start: string;
  scheduled_end: string;
}

export function getReservationSummary(
  id: string,
  params: { roomId?: string; date?: string } = {},
): Promise<FacilityReservationSummary> {
  const qs = new URLSearchParams();
  if (params.roomId) qs.set("room_id", params.roomId);
  if (params.date) qs.set("date", params.date);
  const query = qs.toString();
  return apiClient.get<FacilityReservationSummary>(
    `/facility/reservations/${id}/summary${query ? `?${query}` : ""}`,
  );
}

export function getTaskSummary(id: string): Promise<FacilityTaskSummary> {
  return apiClient.get<FacilityTaskSummary>(`/facility/tasks/${id}/summary`);
}

// ── ERP-508 — Floors ─────────────────────────────────────────────────────────

export interface FloorResponse {
  id: string;
  name: string;
  sequence: number;
  is_active: boolean;
}

export interface FloorCreate {
  name: string;
  sequence?: number;
}

export type FloorUpdate = Partial<FloorCreate>;

export function getFloors(includeInactive = false, q?: string): Promise<FloorResponse[]> {
  return apiClient.get<FloorResponse[]>(`/facility/floors${configListQuery(includeInactive, q)}`);
}

export function createFloor(data: FloorCreate): Promise<FloorResponse> {
  return apiClient.post<FloorResponse>("/facility/floors", data);
}

export function updateFloor(id: string, data: FloorUpdate): Promise<FloorResponse> {
  return apiClient.put<FloorResponse>(`/facility/floors/${id}`, data);
}

export function deleteFloor(id: string): Promise<void> {
  return apiClient.delete<void>(`/facility/floors/${id}`);
}

// ── ERP-508 — Room Types ─────────────────────────────────────────────────────

export interface RoomTypeResponse {
  id: string;
  name: string;
  description: string | null;
  default_rate: string | null;
  is_active: boolean;
}

export interface RoomTypeCreate {
  name: string;
  description?: string | null;
  default_rate?: string | null;
}

export type RoomTypeUpdate = Partial<RoomTypeCreate>;

export function getRoomTypes(includeInactive = false, q?: string): Promise<RoomTypeResponse[]> {
  return apiClient.get<RoomTypeResponse[]>(`/facility/room-types${configListQuery(includeInactive, q)}`);
}

export function createRoomType(data: RoomTypeCreate): Promise<RoomTypeResponse> {
  return apiClient.post<RoomTypeResponse>("/facility/room-types", data);
}

export function updateRoomType(id: string, data: RoomTypeUpdate): Promise<RoomTypeResponse> {
  return apiClient.put<RoomTypeResponse>(`/facility/room-types/${id}`, data);
}

export function deleteRoomType(id: string): Promise<void> {
  return apiClient.delete<void>(`/facility/room-types/${id}`);
}

// ── ERP-508 — Amenities ──────────────────────────────────────────────────────

export interface AmenityResponse {
  id: string;
  name: string;
  description: string | null;
  is_active: boolean;
}

export interface AmenityCreate {
  name: string;
  description?: string | null;
}

export type AmenityUpdate = Partial<AmenityCreate>;

export function getAmenities(includeInactive = false, q?: string): Promise<AmenityResponse[]> {
  return apiClient.get<AmenityResponse[]>(`/facility/amenities${configListQuery(includeInactive, q)}`);
}

export function createAmenity(data: AmenityCreate): Promise<AmenityResponse> {
  return apiClient.post<AmenityResponse>("/facility/amenities", data);
}

export function updateAmenity(id: string, data: AmenityUpdate): Promise<AmenityResponse> {
  return apiClient.put<AmenityResponse>(`/facility/amenities/${id}`, data);
}

export function deleteAmenity(id: string): Promise<void> {
  return apiClient.delete<void>(`/facility/amenities/${id}`);
}

// ── ERP-508 — Services ───────────────────────────────────────────────────────

export interface FacilityServiceResponse {
  id: string;
  name: string;
  description: string | null;
  price: string | null;
  unit: string | null;
  is_active: boolean;
}

export interface FacilityServiceCreate {
  name: string;
  description?: string | null;
  price?: string | null;
  unit?: string | null;
}

export type FacilityServiceUpdate = Partial<FacilityServiceCreate>;

export function getFacilityServices(includeInactive = false, q?: string): Promise<FacilityServiceResponse[]> {
  return apiClient.get<FacilityServiceResponse[]>(`/facility/services${configListQuery(includeInactive, q)}`);
}

export function createFacilityService(data: FacilityServiceCreate): Promise<FacilityServiceResponse> {
  return apiClient.post<FacilityServiceResponse>("/facility/services", data);
}

export function updateFacilityService(id: string, data: FacilityServiceUpdate): Promise<FacilityServiceResponse> {
  return apiClient.put<FacilityServiceResponse>(`/facility/services/${id}`, data);
}

export function deleteFacilityService(id: string): Promise<void> {
  return apiClient.delete<void>(`/facility/services/${id}`);
}

// ── ERP-508 — Rooms ──────────────────────────────────────────────────────────

export interface RoomResponse {
  id: string;
  name: string;
  floor_id: string;
  room_type_id: string | null;
  capacity: number;
  status: RoomStatus;
  is_active: boolean;
  amenity_ids: string[];
}

export interface RoomCreate {
  name: string;
  floor_id: string;
  room_type_id?: string | null;
  capacity: number;
  amenity_ids?: string[];
}

export type RoomUpdate = Partial<RoomCreate> & { status?: RoomStatus };

export interface GetRoomsParams {
  floor_id?: string;
  room_type_id?: string;
  status?: RoomStatus;
  amenity_id?: string;
  q?: string;
}

export function getRooms(params: GetRoomsParams = {}): Promise<RoomResponse[]> {
  const qs = new URLSearchParams();
  if (params.floor_id) qs.set("floor_id", params.floor_id);
  if (params.room_type_id) qs.set("room_type_id", params.room_type_id);
  if (params.status) qs.set("status", params.status);
  if (params.amenity_id) qs.set("amenity_id", params.amenity_id);
  if (params.q) qs.set("q", params.q);
  const query = qs.toString();
  return apiClient.get<RoomResponse[]>(`/facility/rooms${query ? `?${query}` : ""}`);
}

export interface RoomSpeciesCapacity {
  id: string;
  room_id: string;
  species_id: string;
  species_name: string;
  capacity: number;
}

export function getRoomSpeciesCapacities(roomId: string): Promise<RoomSpeciesCapacity[]> {
  return apiClient.get<RoomSpeciesCapacity[]>(`/facility/rooms/${roomId}/species-capacities`);
}

export function createRoomSpeciesCapacity(
  roomId: string,
  data: { species_id: string; capacity: number },
): Promise<RoomSpeciesCapacity> {
  return apiClient.post<RoomSpeciesCapacity>(`/facility/rooms/${roomId}/species-capacities`, data);
}

export function updateRoomSpeciesCapacity(
  roomId: string,
  capacityId: string,
  data: { capacity: number },
): Promise<RoomSpeciesCapacity> {
  return apiClient.put<RoomSpeciesCapacity>(
    `/facility/rooms/${roomId}/species-capacities/${capacityId}`,
    data,
  );
}

export function deleteRoomSpeciesCapacity(roomId: string, capacityId: string): Promise<void> {
  return apiClient.delete<void>(`/facility/rooms/${roomId}/species-capacities/${capacityId}`);
}

export function createRoom(data: RoomCreate): Promise<RoomResponse> {
  return apiClient.post<RoomResponse>("/facility/rooms", data);
}

export function updateRoom(id: string, data: RoomUpdate): Promise<RoomResponse> {
  return apiClient.put<RoomResponse>(`/facility/rooms/${id}`, data);
}

export function deleteRoom(id: string): Promise<void> {
  return apiClient.delete<void>(`/facility/rooms/${id}`);
}

/** A room's spare capacity over a window (figures are for its tightest day).
 * Rooms are shared between reservations, so `available` stays true until the
 * room is full — or, when `test_systems` was passed, until that many no longer fit. */
export interface RoomAvailabilityItem {
  room_id: string;
  room_name: string;
  /** The room's own default capacity. */
  capacity: number;
  /** Capacity with the species housed there (and the requested species) applied. */
  effective_capacity: number;
  booked: number;
  remaining_capacity: number;
  available: boolean;
}

export function getRoomAvailability(params: {
  date_from: string;
  date_to: string;
  exclude_reservation_id?: string;
  species_id?: string;
  test_systems?: number;
}): Promise<RoomAvailabilityItem[]> {
  const qs = new URLSearchParams();
  qs.set("date_from", params.date_from);
  qs.set("date_to", params.date_to);
  if (params.exclude_reservation_id) qs.set("exclude_reservation_id", params.exclude_reservation_id);
  if (params.species_id) qs.set("species_id", params.species_id);
  if (params.test_systems) qs.set("test_systems", String(params.test_systems));
  return apiClient.get<RoomAvailabilityItem[]>(`/facility/rooms/availability?${qs.toString()}`);
}

export interface RoomGridReservationItem {
  reservation_id: string;
  reservation_no: string;
  partner_name: string;
  state: ReservationState;
  check_in: string;
  check_out: string;
}

export interface RoomGridRow {
  room_id: string;
  room_name: string;
  reservations: RoomGridReservationItem[];
}

export function getRoomCalendarGrid(params: {
  date_from: string;
  date_to: string;
  q?: string;
}): Promise<RoomGridRow[]> {
  const qs = new URLSearchParams({ date_from: params.date_from, date_to: params.date_to });
  if (params.q) qs.set("q", params.q);
  return apiClient.get<RoomGridRow[]>(`/facility/rooms/calendar-grid?${qs.toString()}`);
}

export interface RoomReservationsWindowResponse {
  room_id: string;
  room_name: string;
  reservations: FacilityReservationSummary[];
}

export function getRoomReservationsForWindow(
  roomId: string,
  params: { date_from: string; date_to: string },
): Promise<RoomReservationsWindowResponse> {
  const qs = new URLSearchParams({ date_from: params.date_from, date_to: params.date_to });
  return apiClient.get<RoomReservationsWindowResponse>(
    `/facility/rooms/${roomId}/reservations?${qs.toString()}`,
  );
}

export interface LineOccupancyItem {
  date: string;
  test_system_count: number;
}

export function getLineOccupancy(lineId: string): Promise<LineOccupancyItem[]> {
  return apiClient.get<LineOccupancyItem[]>(`/facility/reservation-lines/${lineId}/occupancy`);
}

export function updateLineOccupancy(
  lineId: string,
  entries: LineOccupancyItem[],
): Promise<LineOccupancyItem[]> {
  return apiClient.patch<LineOccupancyItem[]>(`/facility/reservation-lines/${lineId}/occupancy`, {
    entries,
  });
}

export type NecropsyGroup = "main" | "recovery";
export type NecropsySex = "male" | "female" | "both";

/** One removal event against a reservation. Recording it reduces that
 * reservation's occupancy from `date` through checkout — the mechanism that
 * frees up capacity. */
export interface NecropsyRecord {
  id: string;
  reservation_id: string;
  date: string;
  group: NecropsyGroup;
  sex: NecropsySex;
  count_removed: number;
  recorded_by_user_id: string | null;
  recorded_by_name: string | null;
  created_at: string;
}

export interface NecropsyCreate {
  date: string;
  group: NecropsyGroup;
  sex: NecropsySex;
  count_removed: number;
}

export function getNecropsies(reservationId: string): Promise<NecropsyRecord[]> {
  return apiClient.get<NecropsyRecord[]>(`/facility/reservations/${reservationId}/necropsies`);
}

export function createNecropsy(
  reservationId: string,
  data: NecropsyCreate,
): Promise<NecropsyRecord> {
  return apiClient.post<NecropsyRecord>(
    `/facility/reservations/${reservationId}/necropsies`,
    data,
  );
}

// ── ERP-505/506/507 — Reservations ──────────────────────────────────────────

export interface ReservationLine {
  id: string;
  room_id: string;
  room_name: string;
  room_type_id: string | null;
  room_type_name: string | null;
  check_in: string;
  check_out: string;
  line_state: LineState;
}

export interface ReservationLineCreate {
  room_id: string;
  check_in: string;
  check_out: string;
}

export interface ReservationServiceLink {
  id: string;
  service_id: string;
  quantity: number;
}

/** One study-number → colour mapping, authored against a reservation but looked
 * up company-wide *by study number as text* (mirroring the legacy widget), which
 * is why `study_number` is a plain string rather than a study reference. */
export interface ColorSchemeResponse {
  id: string;
  reservation_id: string;
  study_number: string;
  color: string;
}

/** `study_number` defaults to the reservation's own when omitted; `color` must
 * be a `#RRGGBB` hex string — the backend pins that pattern. */
export interface ColorSchemeCreate {
  study_number?: string | null;
  color: string;
}

export interface ReservationListItem {
  id: string;
  reservation_no: string;
  state: ReservationState;
  /** Null when the reservation is not study-related and was booked with no
   * sponsor; `partner_name` is then the empty string. */
  partner_id: string | null;
  partner_name: string;
  checkin_date: string;
  checkout_date: string;
  is_active: boolean;
  study_number: string | null;
}

export interface ReservationResponse {
  id: string;
  reservation_no: string;
  state: ReservationState;
  /** Only required when `is_study_related` — null otherwise. */
  partner_id: string | null;
  checkin_date: string;
  checkout_date: string;
  no_of_test_systems: number;
  species_id: string | null;
  /** Denormalized from HR's species catalog for display — read-only. */
  species_name: string | null;
  study_reference_id: string | null;
  /** Denormalized from Projects for display — read-only. */
  study_title: string | null;
  /** Legacy Odoo's `is_study`. True → partner_id + study_number + study_type
   * are all required; false → `none_study_number` is required instead. */
  is_study_related: boolean;
  study_number: string | null;
  /** The reference number used in place of a study number when the reservation
   * is not tied to a formal study. */
  none_study_number: string | null;
  study_type: StudyType | null;
  /** Free-text snapshots, not HR references — legacy stored them the same way. */
  study_director: string | null;
  coordinator: string | null;
  lead_technician: string | null;
  route_sc_count: number;
  route_iv_count: number;
  route_po_count: number;
  notes: string | null;
  is_active: boolean;
  invoice_id: string | null;
  invoice_number: string | null;
  invoice_status: string | null;
  calendar_event_id: string | null;
  /** Inherited `created_at` — the read-only "Reservation Entered" display. */
  created_at: string | null;
  lines: ReservationLine[];
  service_links: ReservationServiceLink[];
  color_schemes: ColorSchemeResponse[];
}

export interface ReservationCreate {
  /** Required by the backend only when `is_study_related` is true (the default). */
  partner_id?: string | null;
  checkin_date: string;
  checkout_date: string;
  /** Required, at least 1. */
  no_of_test_systems: number;
  /** Required — capacity and the competency gate both key off it. */
  species_id: string;
  study_reference_id?: string | null;
  /** Defaults to true server-side. */
  is_study_related?: boolean;
  study_number?: string | null;
  none_study_number?: string | null;
  study_type?: StudyType | null;
  study_director?: string | null;
  coordinator?: string | null;
  lead_technician?: string | null;
  route_sc_count?: number;
  route_iv_count?: number;
  route_po_count?: number;
  notes?: string | null;
  lines: ReservationLineCreate[];
}

export type ReservationUpdate = Partial<Omit<ReservationCreate, "lines">> & {
  /** The full set of rooms to hold — draft/tentative reservations only.
   * Rooms with scheduled tasks can't be dropped (409). */
  room_ids?: string[];
};

export interface GetReservationsParams {
  state?: ReservationState;
  partner_id?: string;
  date_from?: string;
  date_to?: string;
  room_id?: string;
  /** Reservation no., study number or non-study reference. */
  q?: string;
  /** Column key from the list's sortable headings, "-"-prefixed for descending. */
  sort?: string;
  page?: number;
  size?: number;
}

export function getReservations(params: GetReservationsParams = {}): Promise<Page<ReservationListItem>> {
  const qs = new URLSearchParams();
  if (params.state) qs.set("state", params.state);
  if (params.partner_id) qs.set("partner_id", params.partner_id);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.room_id) qs.set("room_id", params.room_id);
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<ReservationListItem>>(`/facility/reservations${query ? `?${query}` : ""}`);
}

/** Record-pager scope for the reservation list → reservation page (components/shared/RecordPager). */
export const RESERVATION_PAGER_SCOPE = "facility.reservations";

/** One page of the reservation list's ids, in its order — lets the record pager step past the loaded page. */
export const fetchReservationPagerPage: FetchRecordPage = (query, page, size) =>
  getReservations({ ...(query as GetReservationsParams), page, size }).then((r) => ({
    ids: r.items.map((res) => res.id),
    total: r.total,
  }));

export function getReservation(id: string): Promise<ReservationResponse> {
  return apiClient.get<ReservationResponse>(`/facility/reservations/${id}`);
}

/** A minimal, facility-owned view of a Projects study, for the
 * reservation form's study picker. The sponsor/client/director/coordinator/
 * technician id+name pairs let the form auto-populate its own fields on
 * selection — `null` when the study has none, so the form can fall back to
 * manual selection instead of forcing an empty value. */
export interface StudyLookupItem {
  id: string;
  study_number: string | null;
  title: string;
  sponsor_id: string | null;
  sponsor_name: string | null;
  client_id: string | null;
  client_name: string | null;
  study_director_id: string | null;
  study_director_name: string | null;
  study_coordinator_id: string | null;
  study_coordinator_name: string | null;
  lead_technician_id: string | null;
  lead_technician_name: string | null;
  /** The study's species as Projects names it. */
  study_species_name: string | null;
  /** The matching HR species the reservation stores (matched by name), or
   * null when the study has no species or HR has none of that name. */
  species_id: string | null;
  species_name: string | null;
}

/** `partnerId` limits results to that sponsor's studies (matched on the
 * study's sponsor or client). */
export function searchStudiesForReservation(
  q: string,
  partnerId?: string,
): Promise<StudyLookupItem[]> {
  const qs = new URLSearchParams();
  if (q) qs.set("q", q);
  if (partnerId) qs.set("partner_id", partnerId);
  const query = qs.toString();
  return apiClient.get<StudyLookupItem[]>(
    `/facility/reservations/studies${query ? `?${query}` : ""}`,
  );
}

export function createReservation(data: ReservationCreate): Promise<ReservationResponse> {
  return apiClient.post<ReservationResponse>("/facility/reservations", data);
}

export function updateReservation(id: string, data: ReservationUpdate): Promise<ReservationResponse> {
  return apiClient.patch<ReservationResponse>(`/facility/reservations/${id}`, data);
}

export function deleteReservation(id: string): Promise<void> {
  return apiClient.delete<void>(`/facility/reservations/${id}`);
}

export interface BulkDeleteFailure {
  id: string;
  reason: string;
}

export interface BulkDeleteResult {
  deleted_ids: string[];
  failed: BulkDeleteFailure[];
}

/** Soft-deletes every id in one request — a reservation with a generated
 * invoice fails with a per-item reason rather than aborting the whole batch,
 * so a partial selection still deletes what it safely can. */
export function bulkDeleteReservations(ids: string[]): Promise<BulkDeleteResult> {
  return apiClient.post<BulkDeleteResult>(`/facility/reservations/bulk-delete`, {
    reservation_ids: ids,
  });
}

export function setTentativeReservation(id: string): Promise<ReservationResponse> {
  return apiClient.post<ReservationResponse>(`/facility/reservations/${id}/set-tentative`, {});
}

export function confirmReservation(id: string): Promise<ReservationResponse> {
  return apiClient.post<ReservationResponse>(`/facility/reservations/${id}/confirm`, {});
}

export function cancelReservation(id: string): Promise<ReservationResponse> {
  return apiClient.post<ReservationResponse>(`/facility/reservations/${id}/cancel`, {});
}

export function completeReservation(id: string): Promise<ReservationResponse> {
  return apiClient.post<ReservationResponse>(`/facility/reservations/${id}/complete`, {});
}

export function setDraftReservation(id: string): Promise<ReservationResponse> {
  return apiClient.post<ReservationResponse>(`/facility/reservations/${id}/set-draft`, {});
}

export interface ReservationInvoiceCreate {
  journal_id: string;
  account_id: string;
  invoice_date: string;
  due_date?: string | null;
}

export function generateReservationInvoice(
  id: string,
  data: ReservationInvoiceCreate,
): Promise<ReservationResponse> {
  return apiClient.post<ReservationResponse>(`/facility/reservations/${id}/generate-invoice`, data);
}

export function addReservationService(
  id: string,
  data: { service_id: string; quantity?: number },
): Promise<ReservationResponse> {
  return apiClient.post<ReservationResponse>(`/facility/reservations/${id}/services`, data);
}

export function removeReservationService(id: string, serviceLinkId: string): Promise<ReservationResponse> {
  return apiClient.delete<ReservationResponse>(`/facility/reservations/${id}/services/${serviceLinkId}`);
}

/** Both colour-scheme mutations return the *whole* reservation, so the caller
 * re-reads `color_schemes` in one round trip — there is no separate GET. */
export function createColorScheme(
  reservationId: string,
  data: ColorSchemeCreate,
): Promise<ReservationResponse> {
  return apiClient.post<ReservationResponse>(
    `/facility/reservations/${reservationId}/color-scheme`,
    data,
  );
}

export function deleteColorScheme(
  reservationId: string,
  colorSchemeId: string,
): Promise<ReservationResponse> {
  return apiClient.delete<ReservationResponse>(
    `/facility/reservations/${reservationId}/color-scheme/${colorSchemeId}`,
  );
}

// ── HR catalog reads — skills & species ──────────────────────────────────────
// HR owns the skill/species master data (HR → Training Setup). These read-only
// projections live under /facility and are gated on `facility:read`, so a
// Facility Coordinator/Manager can populate a dropdown without holding HR's
// `training_config` permission.

export interface CatalogRef {
  id: string;
  name: string;
}

export function getSkills(q?: string): Promise<CatalogRef[]> {
  return apiClient.get<CatalogRef[]>(
    `/facility/skills${q ? `?q=${encodeURIComponent(q)}` : ""}`,
  );
}

export function getSpecies(q?: string): Promise<CatalogRef[]> {
  return apiClient.get<CatalogRef[]>(
    `/facility/species${q ? `?q=${encodeURIComponent(q)}` : ""}`,
  );
}

// ── ERP-510 — Task Types ─────────────────────────────────────────────────────
// A task type is a thin overlay on an HR training skill: HR owns the name, this
// row owns only the default duration. `skill_name` is denormalized for display.

export interface TaskTypeResponse {
  id: string;
  skill_id: string;
  skill_name: string;
  default_duration_minutes: number | null;
  is_active: boolean;
  /** Referenced by a task, schedule or child task — its skill is then locked. */
  in_use: boolean;
}

export interface TaskTypeCreate {
  skill_id: string;
  default_duration_minutes?: number | null;
}

/** `skill_id` is fixed at creation — re-pointing it would rename every task,
 *  calendar event and note that resolves its name through this row. */
export interface TaskTypeUpdate {
  /** Only accepted while the task type is not `in_use` (409 otherwise). */
  skill_id?: string;
  default_duration_minutes?: number | null;
  is_active?: boolean;
}

export function getTaskTypes(includeInactive = false, q?: string): Promise<TaskTypeResponse[]> {
  return apiClient.get<TaskTypeResponse[]>(`/facility/task-types${configListQuery(includeInactive, q)}`);
}

export function createTaskType(data: TaskTypeCreate): Promise<TaskTypeResponse> {
  return apiClient.post<TaskTypeResponse>("/facility/task-types", data);
}

export function updateTaskType(id: string, data: TaskTypeUpdate): Promise<TaskTypeResponse> {
  return apiClient.put<TaskTypeResponse>(`/facility/task-types/${id}`, data);
}

export function deleteTaskType(id: string): Promise<void> {
  return apiClient.delete<void>(`/facility/task-types/${id}`);
}

// ── ERP-513 / ERP-514 — Schedule Details ─────────────────────────────────────

export type SchedulePattern = "single" | "every_day" | "weekdays_only" | "custom";

export interface ScheduleDetailPersonnelLink {
  id: string;
  user_id: string;
  is_primary: boolean;
}

export interface ScheduleDetailPersonnelLinkCreate {
  user_id: string;
  is_primary?: boolean;
}

export interface ScheduleDetailResponse {
  id: string;
  reservation_id: string;
  task_type_id: string;
  no_of_test_systems: number;
  dosing_interval_minutes: number | null;
  schedule_pattern: SchedulePattern;
  /** ISO dates (yyyy-MM-dd), only populated for the `custom` pattern. */
  selected_dates: string[] | null;
  /** ISO date (yyyy-MM-dd) — the pattern's first occurrence. Null for the
   * `custom` pattern (whose anchor is the earliest of `selected_dates`) and
   * for rows created before the column existed. */
  start_date: string | null;
  /** HH:mm:ss as serialized by the backend's `time` column. */
  start_time: string;
  allow_overtime: boolean;
  /** Waives the skill/competency gate for this schedule detail, every
   * occurrence materialized from it, and every child task under it. */
  is_non_skilled: boolean;
  calendar_event_id: string | null;
  personnel_links: ScheduleDetailPersonnelLink[];
  /** Set when the study planner wrote this schedule: its people are on each
   *  occurrence's calendar entry, listed in occurrence_people. */
  plan_id?: string | null;
  occurrence_people?: { user_id: string; name: string; occurrences: number }[];
}

export interface ScheduleDetailCreate {
  task_type_id: string;
  no_of_test_systems?: number;
  dosing_interval_minutes?: number | null;
  schedule_pattern?: SchedulePattern;
  selected_dates?: string[] | null;
  /** ISO date (yyyy-MM-dd). Required for `single`/`every_day`/
   * `weekdays_only` and must fall inside the reservation's check-in/check-out
   * window; ignored for `custom`, whose anchor is the earliest selected date. */
  start_date: string | null;
  start_time: string;
  allow_overtime?: boolean;
  is_non_skilled?: boolean;
  personnel_links: ScheduleDetailPersonnelLinkCreate[];
}

export interface ScheduleDetailReschedule {
  new_start_time: string;
  recurrence_update?: RecurrenceUpdateMode;
}

export function listScheduleDetails(reservationId: string): Promise<ScheduleDetailResponse[]> {
  return apiClient.get<ScheduleDetailResponse[]>(
    `/facility/reservations/${reservationId}/schedule-details`,
  );
}

export function createScheduleDetail(
  reservationId: string,
  data: ScheduleDetailCreate,
): Promise<ScheduleDetailResponse> {
  return apiClient.post<ScheduleDetailResponse>(
    `/facility/reservations/${reservationId}/schedule-details`,
    data,
  );
}

export function getScheduleDetail(id: string): Promise<ScheduleDetailResponse> {
  return apiClient.get<ScheduleDetailResponse>(`/facility/schedule-details/${id}`);
}

export function rescheduleScheduleDetail(
  id: string,
  data: ScheduleDetailReschedule,
): Promise<ScheduleDetailResponse> {
  return apiClient.patch<ScheduleDetailResponse>(
    `/facility/schedule-details/${id}/reschedule`,
    data,
  );
}

// ── ERP-519 — Dosing Interval Groups ─────────────────────────────────────────

export interface ScheduleGroupResponse {
  id: string;
  schedule_detail_id: string;
  group_label: string;
  group_size: number;
  computed_start_offset_minutes: number;
}

export interface ScheduleGroupCreate {
  group_label: string;
  group_size: number;
}

export function listScheduleGroups(scheduleDetailId: string): Promise<ScheduleGroupResponse[]> {
  return apiClient.get<ScheduleGroupResponse[]>(
    `/facility/schedule-details/${scheduleDetailId}/groups`,
  );
}

export function createScheduleGroup(
  scheduleDetailId: string,
  data: ScheduleGroupCreate,
): Promise<ScheduleGroupResponse> {
  return apiClient.post<ScheduleGroupResponse>(
    `/facility/schedule-details/${scheduleDetailId}/groups`,
    data,
  );
}

// ── ERP-534 — Personnel availability, assignment & open tasks ───────────────

export interface PersonnelAvailabilityCheck {
  user_ids: string[];
  start_at: string;
  end_at: string;
  /** Optional competency probe. Supplying `task_type_id` (and the reservation's
   * `species_id`) makes the dry run also surface a `skill_mismatch` — the one
   * conflict the form can offer no override for, so it is worth catching before
   * submit. Omitted, the probe checks timing only, exactly as it used to. */
  task_type_id?: string | null;
  species_id?: string | null;
  is_non_skilled?: boolean;
}

/** Dry run — 204 on success, or one of the four 409 conflict shapes below.
 * Changes nothing server-side, so it is safe to call on every keystroke
 * (debounced) while a schedule detail is being filled in. */
export function checkPersonnelAvailability(data: PersonnelAvailabilityCheck): Promise<void> {
  return apiClient.post<void>("/facility/schedule-details/check-availability", data);
}

export interface OpenTaskItem {
  id: string;
  kind: "task" | "child_task";
  task_type_id: string;
  task_type_name: string;
  room_id: string | null;
  room_name: string | null;
  reservation_id: string;
  reservation_no: string;
  scheduled_start: string;
  scheduled_end: string;
  calendar_event_id: string | null;
  assigned_count: number;
  assigned_user_ids: string[];
  expected_count: number;
  /** Denormalized `#RRGGBB` tint for the scheduler's blocks, resolved from the
   * occurrence's reservation's study number through the company-wide colour
   * scheme table. Null when the study has no colour (or no study number). */
  study_color: string | null;
}

export interface GetOpenTasksParams {
  date_from: string;
  date_to: string;
  task_type_id?: string;
}

export function getOpenTasks(params: GetOpenTasksParams): Promise<OpenTaskItem[]> {
  const qs = new URLSearchParams({ date_from: params.date_from, date_to: params.date_to });
  if (params.task_type_id) qs.set("task_type_id", params.task_type_id);
  return apiClient.get<OpenTaskItem[]>(`/facility/tasks/open?${qs.toString()}`);
}

/** Every occurrence (task or child task) belonging to one reservation, staffed
 * or not — unlike `getOpenTasks`, which only ever returns understaffed work.
 * Backs the "pick a reservation, then an event on it" assignment flow, where
 * the caller needs to see who is already on an event before adding someone. */
export function getReservationTasks(reservationId: string): Promise<OpenTaskItem[]> {
  return apiClient.get<OpenTaskItem[]>(`/facility/reservations/${reservationId}/tasks`);
}

/** User ids certified to perform `task_type_id`'s skill for `species_id` —
 * backs the Personnel picker's pre-filter. Submitting still runs the full
 * `skill_mismatch` gate server-side regardless; this only narrows the
 * picker's candidate pool. */
export function getCompetentPersonnel(params: {
  task_type_id: string;
  species_id: string;
}): Promise<string[]> {
  const qs = new URLSearchParams(params);
  return apiClient.get<string[]>(`/facility/personnel/competent?${qs.toString()}`);
}

export interface TaskResponse {
  id: string;
  reservation_id: string;
  task_type_id: string;
  room_id: string;
  schedule_detail_id: string | null;
  scheduled_start: string;
  scheduled_end: string;
  calendar_event_id: string | null;
  /** Read from the task event's CalendarAttendee rows, never a facility column. */
  attendee_user_ids: string[];
  /** Read-only display of the competency waiver — set at creation (standalone)
   * or inherited from the parent schedule detail (materialized occurrence). */
  is_non_skilled: boolean;
}

export type ChildTaskKind = "general" | "blood_collection";
export type TimeUnit = "minutes" | "hours";
export type RelativeTo = "before_dose" | "after_dose";

export interface ChildTaskResponse {
  id: string;
  schedule_detail_id: string;
  kind: ChildTaskKind;
  task_type_id: string;
  time_point_value: number | null;
  time_point_unit: TimeUnit | null;
  relative_to: RelativeTo | null;
  calendar_event_id: string | null;
  /** The coordinator's own choice (general) or the offset-computed window
   * (blood_collection) — real columns, not just derived from the linked
   * calendar event, so a listing never has to join out to Calendar. */
  scheduled_start: string;
  scheduled_end: string;
  /** Whether creation bypassed the leave/calendar half of the availability
   * gate for this task's assignees — mirrors `ScheduleDetailResponse`'s. */
  allow_overtime: boolean;
  is_non_skilled: boolean;
  /** Facility-owned link rows, unlike a FacilityTask's calendar attendees. */
  personnel_user_ids: string[];
  /** ERP-527 mark-complete state, mirroring `TaskResponse`'s. */
  is_completed: boolean;
  completed_at: string | null;
}

/** ERP-520 — `kind` decides which fields are legal, each disjoint from the
 * other: a `blood_collection` task requires all three time-point fields and
 * rejects `start_date`/`start_time`; a `general` one requires
 * `start_date`/`start_time` and rejects the time-point fields (the backend's
 * own validator rejects any mismatch with a 422).
 *
 * There is deliberately no `is_non_skilled` here: a child task always inherits
 * its parent schedule detail's waiver. */
export interface ChildTaskCreate {
  kind: ChildTaskKind;
  task_type_id: string;
  personnel_user_ids: string[];
  time_point_value?: number | null;
  time_point_unit?: TimeUnit | null;
  relative_to?: RelativeTo | null;
  start_date?: string | null;
  start_time?: string | null;
  /** Mirrors `ScheduleDetailCreate.allow_overtime` — skips the leave/calendar
   * half of the availability gate; the hour-cap check always runs and is
   * never bypassable here. */
  allow_overtime?: boolean;
  /** "No certification required" for this child task alone. The parent
   * schedule detail's own flag also waives it. */
  is_non_skilled?: boolean;
}

export interface ChildTaskSummary {
  kind: ChildTaskKind;
  task_type_name: string;
  reservation_id: string;
  reservation_no: string;
  scheduled_start: string;
  scheduled_end: string;
}

export function listChildTasks(scheduleDetailId: string): Promise<ChildTaskResponse[]> {
  return apiClient.get<ChildTaskResponse[]>(
    `/facility/schedule-details/${scheduleDetailId}/child-tasks`,
  );
}

export function createChildTask(
  scheduleDetailId: string,
  data: ChildTaskCreate,
): Promise<ChildTaskResponse> {
  return apiClient.post<ChildTaskResponse>(
    `/facility/schedule-details/${scheduleDetailId}/child-tasks`,
    data,
  );
}

export function getChildTaskSummary(childTaskId: string): Promise<ChildTaskSummary> {
  return apiClient.get<ChildTaskSummary>(`/facility/child-tasks/${childTaskId}/summary`);
}

/** `force` maps to the endpoint's `?force=` override — it re-runs the
 * availability check with `allow_overtime`, so only pass it after the user has
 * explicitly acknowledged a 409. */
export function assignTaskPersonnel(
  taskId: string,
  userId: string,
  force = false,
): Promise<TaskResponse> {
  return apiClient.post<TaskResponse>(
    `/facility/tasks/${taskId}/assign${force ? "?force=true" : ""}`,
    { user_id: userId },
  );
}

export function unassignTaskPersonnel(taskId: string, userId: string): Promise<TaskResponse> {
  return apiClient.delete<TaskResponse>(`/facility/tasks/${taskId}/assign/${userId}`);
}

export function assignChildTaskPersonnel(
  childTaskId: string,
  userId: string,
  force = false,
): Promise<ChildTaskResponse> {
  return apiClient.post<ChildTaskResponse>(
    `/facility/child-tasks/${childTaskId}/assign${force ? "?force=true" : ""}`,
    { user_id: userId },
  );
}

export function unassignChildTaskPersonnel(
  childTaskId: string,
  userId: string,
): Promise<ChildTaskResponse> {
  return apiClient.delete<ChildTaskResponse>(
    `/facility/child-tasks/${childTaskId}/assign/${userId}`,
  );
}

export interface TaskReschedule {
  new_start_at: string;
  new_end_at: string;
}

/** Moves a *single* occurrence. Distinct from `rescheduleScheduleDetail`,
 * which moves the recurring template and cascades. Child tasks have no
 * equivalent endpoint — they carry no time columns of their own. */
export function rescheduleTask(taskId: string, data: TaskReschedule): Promise<TaskResponse> {
  return apiClient.patch<TaskResponse>(`/facility/tasks/${taskId}/reschedule`, data);
}

/** One `FacilityTask` occurrence a user is assigned to. Child tasks are not
 * included — the backend joins `FacilityTask` to `CalendarAttendee`, and a
 * child task's personnel are facility link rows, not calendar attendees. */
export interface PersonnelScheduleItem {
  id: string;
  /** Since ERP-527 this read unions both occurrence shapes — child-task
   * assignments live in a link table, not in CalendarAttendee, and were
   * missing from the schedule before. Routes assign/unassign to the right
   * endpoint, exactly as on `OpenTaskItem`. */
  kind: "task" | "child_task";
  task_type_id: string;
  task_type_name: string;
  /** Null for a child task: it hangs off a schedule detail, which has no room. */
  room_name: string | null;
  reservation_id: string;
  reservation_no: string;
  scheduled_start: string;
  scheduled_end: string;
  calendar_event_id: string;
  /** Same tint as `OpenTaskItem.study_color` — `SchedulerGrid` builds its blocks
   * from *both* reads, so a colour on only one would leave half the grid plain. */
  study_color: string | null;
}

export function getPersonnelSchedule(
  userId: string,
  params: { date_from: string; date_to: string },
): Promise<PersonnelScheduleItem[]> {
  const qs = new URLSearchParams({ date_from: params.date_from, date_to: params.date_to });
  return apiClient.get<PersonnelScheduleItem[]>(
    `/facility/personnel/${userId}/schedule?${qs.toString()}`,
  );
}

// ── ERP-527 — Today's tasks & mark complete ─────────────────────────────────

/** One occurrence on the signed-in technician's day. Flatter than
 * `OpenTaskItem` on purpose: this list is read by the person doing the work,
 * so it carries display names and completion state rather than headcounts. */
export interface TodayTaskItem {
  id: string;
  /** Routes the complete call to the task vs. child-task endpoint. */
  kind: "task" | "child_task";
  task_type_name: string;
  /** Null for a child task — it hangs off a schedule detail, which has no room. */
  room_name: string | null;
  reservation_no: string;
  scheduled_start: string;
  scheduled_end: string;
  is_completed: boolean;
  completed_at: string | null;
  /** Why it is on your list: you do the work, you created it, or both. */
  my_roles: ("assigned" | "organizer")[];
  /** The same detailed card Today's Activity shows — for the card view. */
  activity: TodayActivityItem | null;
  /** Completion is shared: whoever marked it done, for everyone on it. */
  completed_by_name: string | null;
  /** Written by the study planner: accept / decline and Started / Done / Couldn't do. */
  is_plan_task?: boolean;
  /** Your calendar answer: needs_action | accepted | declined | tentative. */
  my_response?: string | null;
  plan_state?: PlanTaskState | null;
}

/** How a study-planner task stands (facility/planner/progress.py). */
export type PlanTaskState = "planned" | "started" | "done" | "not_done" | "missed";

/** `today` is an optional yyyy-MM-dd override — the backend otherwise uses the
 * UTC date, which can be the wrong day for a client in another timezone. */
export function getMyTodayTasks(today?: string): Promise<TodayTaskItem[]> {
  return apiClient.get<TodayTaskItem[]>(
    `/facility/tasks/my-today${today ? `?today=${today}` : ""}`,
  );
}

export function completeTask(taskId: string): Promise<TaskResponse> {
  return apiClient.patch<TaskResponse>(`/facility/tasks/${taskId}/complete`, {});
}

// ── Today's Activity Dashboard — company-wide kiosk view ────────────────────
// Unlike TodayTaskItem (one technician's own day), this is unfiltered by
// assignee and carries the display data a passerby needs: personnel names
// and the study's colour tag. Legacy parity: the Events Dashboard client
// action in facility_reservation.

export interface TodayActivityItem {
  id: string;
  kind: "task" | "child_task";
  task_type_name: string;
  room_name: string | null;
  reservation_no: string;
  study_number: string | null;
  color: string | null;
  scheduled_start: string;
  scheduled_end: string;
  personnel_names: string[];
  /** Everyone involved — organizer, assigned staff, study team — with why. */
  people: TodayActivityPerson[];
  is_completed: boolean;
  completed_at: string | null;
  /** Who marked it done — one shared completion for everyone on it. */
  completed_by_name: string | null;
  /** A child task's own kind; null for a scheduled task. */
  child_task_kind: "general" | "blood_collection" | null;
  room_type_name: string | null;
  study_title: string | null;
  sponsor_name: string | null;
  species_name: string | null;
  /** Test systems this activity covers (its schedule's count, else the reservation's). */
  test_system_count: number | null;
  checkin_date: string | null;
  checkout_date: string | null;
}

export interface TodayActivityPerson {
  name: string;
  roles: string[];
}

export interface TodayActivityDashboardResponse {
  date: string;
  items: TodayActivityItem[];
}

/** `today` is an optional yyyy-MM-dd override — the backend otherwise uses the
 * UTC date, which can be the wrong day for a client in another timezone. */
export function getTodayActivityDashboard(
  today?: string,
): Promise<TodayActivityDashboardResponse> {
  return apiClient.get<TodayActivityDashboardResponse>(
    `/facility/dashboard/today${today ? `?today=${today}` : ""}`,
  );
}

export function completeChildTask(childTaskId: string): Promise<ChildTaskResponse> {
  return apiClient.patch<ChildTaskResponse>(
    `/facility/child-tasks/${childTaskId}/complete`,
    {},
  );
}

// ── ERP-528 — Suggested time slots ──────────────────────────────────────────

/** A free window the backend found for one person. Structurally identical to
 * `ConflictDialog`'s own `SuggestedSlot`, which is what consumes it. */
export interface SuggestedSlot {
  start_at: string;
  end_at: string;
}

export interface SuggestSlotsParams {
  duration_minutes: number;
  /** yyyy-MM-dd — the first day of the scan window. */
  date_range_start: string;
  days_to_scan?: number;
  /** The work's other assignees — a slot is only offered when they are free
   * too, so picking one doesn't just move the clash onto someone else. */
  other_user_ids?: string[];
}

/** Read-only: suggesting a slot assigns nobody, so this is `facility.read`
 * gated and safe to call straight from a conflict dialog. */
export function suggestAvailableSlots(
  userId: string,
  params: SuggestSlotsParams,
): Promise<SuggestedSlot[]> {
  const qs = new URLSearchParams({
    duration_minutes: String(params.duration_minutes),
    date_range_start: params.date_range_start,
  });
  if (params.days_to_scan != null) qs.set("days_to_scan", String(params.days_to_scan));
  for (const id of params.other_user_ids ?? []) qs.append("other_user_ids", id);
  return apiClient.get<SuggestedSlot[]>(
    `/facility/personnel/${userId}/suggest-slots?${qs.toString()}`,
  );
}

// ── ERP-529 / ERP-530 — Floor plan layout ───────────────────────────────────
// The layout columns are `Numeric(x, 2)` on the backend, so they arrive as JSON
// strings like every other Decimal in this file (`default_rate`, `price`). The
// editor works in whole pixels and rounds before sending — the schema pins
// `decimal_places=2`, so an un-rounded float would be rejected.

export type ConnectionType = "door" | "hallway" | "adjacent";

/** PATCH body for the debounced drag/resize save. Every field is optional: a
 * drag sends only top/left, a resize only width/height, and the backend's
 * `exclude_unset` leaves anything omitted alone. */
export interface RoomLayoutUpdate {
  layout_top?: number | null;
  layout_left?: number | null;
  layout_width?: number | null;
  layout_height?: number | null;
}

export interface RoomLayoutResponse {
  id: string;
  layout_top: string | null;
  layout_left: string | null;
  layout_width: string | null;
  layout_height: string | null;
}

/** A room as the canvas needs it — identity + placement, without
 * `RoomResponse.amenity_ids`. */
export interface FloorLayoutRoom extends RoomLayoutResponse {
  name: string;
  room_type_id: string | null;
  capacity: number;
  status: RoomStatus;
}

export interface RoomConnectionCreate {
  room_a_id: string;
  room_b_id: string;
  /** Defaults to `door` server-side. */
  connection_type?: ConnectionType;
}

/** The pair is undirected and normalized server-side (the lexicographically
 * smaller UUID is always stored as `room_a_id`), so the orientation here will
 * not necessarily match the order the two rooms were clicked in. */
export interface RoomConnectionResponse {
  id: string;
  room_a_id: string;
  room_b_id: string;
  connection_type: ConnectionType;
}

/** The whole floor plan in one payload — rooms and connections together, so
 * the editor never fans out a request per room. */
export interface FloorLayoutResponse {
  floor_id: string;
  floor_name: string;
  rooms: FloorLayoutRoom[];
  connections: RoomConnectionResponse[];
}

/** `facility:read` — the read-only floor plan view works for every role. */
export function getFloorLayout(floorId: string): Promise<FloorLayoutResponse> {
  return apiClient.get<FloorLayoutResponse>(`/facility/floors/${floorId}/layout`);
}

/** `facility:manage_config` — a floor plan is facility configuration. */
export function updateRoomLayout(
  roomId: string,
  data: RoomLayoutUpdate,
): Promise<RoomLayoutResponse> {
  return apiClient.patch<RoomLayoutResponse>(`/facility/rooms/${roomId}/layout`, data);
}

export function createRoomConnection(data: RoomConnectionCreate): Promise<RoomConnectionResponse> {
  return apiClient.post<RoomConnectionResponse>("/facility/room-connections", data);
}

export function deleteRoomConnection(id: string): Promise<void> {
  return apiClient.delete<void>(`/facility/room-connections/${id}`);
}

// ── ERP-532 — Reservation activity analytics ────────────────────────────────

export type ActivityGroupBy = "study" | "sponsor" | "study_type" | "room" | "week" | "month";

/** One bucket. `group_key` is the raw grouping value (a study number, a partner
 * id, an enum value, or an ISO period start) and is null for the "Unspecified"
 * bucket; `group_label` is what the table renders. `duration_hours` is a
 * Decimal, so it arrives as a string. */
export interface ActivityAnalyticsRow {
  group_key: string | null;
  group_label: string;
  activity_count: number;
  duration_hours: string;
}

export interface ActivityAnalyticsResponse {
  group_by: ActivityGroupBy;
  date_from: string;
  date_to: string;
  total_activity_count: number;
  total_duration_hours: string;
  rows: ActivityAnalyticsRow[];
}

export interface ActivityAnalyticsParams {
  /** yyyy-MM-dd, inclusive — filters on the reservation's check-in date. */
  date_from: string;
  date_to: string;
  group_by?: ActivityGroupBy;
}

export function getActivityAnalytics(
  params: ActivityAnalyticsParams,
): Promise<ActivityAnalyticsResponse> {
  const qs = new URLSearchParams({ date_from: params.date_from, date_to: params.date_to });
  if (params.group_by) qs.set("group_by", params.group_by);
  return apiClient.get<ActivityAnalyticsResponse>(
    `/facility/reports/activity-analytics?${qs.toString()}`,
  );
}

/** One individual scheduled activity — the drill-down level beneath an
 * ActivityAnalyticsRow bucket. Carries the same raw grouping keys the
 * aggregate buckets by (`sponsor_id`, `room_id`, `reservation_checkin`) so
 * the UI can re-bucket these rows under whichever tab is active without a
 * second request. */
export interface ActivityDetailRow {
  id: string;
  reservation_id: string;
  reservation_no: string;
  study_number: string | null;
  sponsor_id: string | null;
  sponsor_name: string | null;
  study_type: StudyType | null;
  room_id: string;
  room_name: string | null;
  reservation_checkin: string;
  reservation_checkout: string;
  activity_name: string;
  activity_date: string;
  day_of_week: string;
  start_time: string;
  end_time: string;
  duration_hours: string;
}

export interface ActivityDetailResponse {
  date_from: string;
  date_to: string;
  total_activity_count: number;
  rows: ActivityDetailRow[];
}

/** Independent of `group_by` — this is the flat row set behind every bucket
 * in every grouping mode, so switching tabs never re-fetches it. */
export function getActivityAnalyticsDetail(
  params: Omit<ActivityAnalyticsParams, "group_by">,
): Promise<ActivityDetailResponse> {
  const qs = new URLSearchParams({ date_from: params.date_from, date_to: params.date_to });
  return apiClient.get<ActivityDetailResponse>(
    `/facility/reports/activity-analytics/detail?${qs.toString()}`,
  );
}

// ── ERP-531 — PDF Reports ───────────────────────────────────────────────────
// All four are backend-rendered via core/report_engine (WeasyPrint), opened
// via `window.open` on a blob URL — the same idiom as sop-tracker's report
// PDFs and the HR document downloads.

export interface DateRangeParams {
  /** yyyy-MM-dd, inclusive. */
  date_from: string;
  date_to: string;
}

/** Reservations checking in within the range. */
export function fetchCheckinDetailPdf(params: DateRangeParams, inline = true): Promise<Blob> {
  const qs = new URLSearchParams({ ...params, inline: String(inline) });
  return apiClient.getBlob(`/facility/reports/check-in-detail?${qs.toString()}`);
}

/** Reservations checking out within the range. */
export function fetchCheckoutDetailPdf(params: DateRangeParams, inline = true): Promise<Blob> {
  const qs = new URLSearchParams({ ...params, inline: String(inline) });
  return apiClient.getBlob(`/facility/reports/check-out-detail?${qs.toString()}`);
}

/** One room's identity plus its reservation history over the range. */
export function fetchRoomDetailPdf(
  params: { room_id: string } & DateRangeParams,
  inline = true,
): Promise<Blob> {
  const qs = new URLSearchParams({ ...params, inline: String(inline) });
  return apiClient.getBlob(`/facility/reports/room-detail?${qs.toString()}`);
}

/** Rooms ranked by number of bookings in the range. */
export function fetchRoomUsagePdf(params: DateRangeParams, inline = true): Promise<Blob> {
  const qs = new URLSearchParams({ ...params, inline: String(inline) });
  return apiClient.getBlob(`/facility/reports/room-usage?${qs.toString()}`);
}

/** A printable day-bucketed schedule for the range, optionally narrowed to one room or person. */
export function fetchCalendarPrintPdf(
  params: DateRangeParams & { room_id?: string; user_id?: string },
  inline = true,
): Promise<Blob> {
  const qs = new URLSearchParams({
    date_from: params.date_from,
    date_to: params.date_to,
    inline: String(inline),
  });
  if (params.room_id) qs.set("room_id", params.room_id);
  if (params.user_id) qs.set("user_id", params.user_id);
  return apiClient.getBlob(`/facility/reports/calendar-print?${qs.toString()}`);
}

// ── ERP-534 / ERP-528 — Conflict payload shapes ─────────────────────────────

/** The `code` on a 409 from any endpoint that runs `check_personnel_availability`. */
export type FacilityConflictCode =
  | "calendar_conflict"
  | "leave_conflict"
  | "hour_cap_exceeded"
  | "skill_mismatch";

/** `leave_conflict` rows — `user_id` is null when the employee on leave has no
 * linked user account. Deliberately *not* `ConflictInfo`-shaped; see
 * `normalizeFacilityConflicts`. */
export interface LeaveConflictInfo {
  user_id: string | null;
  user_name?: string | null;
  leave_id: string;
  start_date: string;
  end_date: string;
  leave_type: string;
}

/** `hour_cap_exceeded` rows. Structurally unlike the other two — no event, no
 * dates — so these are never normalized into `ConflictInfo`; render them with
 * `HourCapBanner` instead. */
/** Decimal hours as people read them: 11.0333 → "11 h 2 min", 8 → "8 h",
 * 0.75 → "45 min". Rounded to the nearest minute — scheduled hours are sums
 * of task durations, so the long float tail (11.033333…) is just noise. */
export function formatHours(value: number | string): string {
  const totalMinutes = Math.round(Number(value) * 60);
  if (!Number.isFinite(totalMinutes)) return String(value);
  const sign = totalMinutes < 0 ? "-" : "";
  const abs = Math.abs(totalMinutes);
  const h = Math.floor(abs / 60);
  const m = abs % 60;
  if (h === 0) return `${sign}${m} min`;
  return m === 0 ? `${sign}${h} h` : `${sign}${h} h ${m} min`;
}

export interface HourCapConflictInfo {
  user_id: string;
  cap: "daily" | "weekly";
  projected_hours: number;
  max_hours: number;
}

/** `skill_mismatch` rows — one per uncertified assignee, naming the skill ×
 * species combination they hold no approved HR hands-on record for.
 *
 * Structurally unlike all three of the above: it is not a timing fact at all, so
 * it has no dates, no event and no projected hours. Crucially it is also the one
 * conflict `force`/`allow_overtime` never bypasses server-side — assigning an
 * uncertified technician is a compliance breach, not a scheduling judgement — so
 * it must be rendered with no override affordance whatsoever. */
export interface SkillMismatchConflictInfo {
  user_id: string;
  user_email: string | null;
  user_name: string | null;
  skill_id: string;
  skill_name: string;
  species_id: string;
  species_name: string;
}

/** Wording to pass to `ConflictDialog`'s `message` prop for a leave conflict,
 * matching the backend's own copy. */
export const LEAVE_CONFLICT_MESSAGE =
  "This time conflicts with approved leave for one or more assignees.";

/**
 * Coerce a facility 409's `details.conflicts` into `ConflictInfo[]` so
 * `ConflictDialog` can render it.
 *
 * - `calendar_conflict` rows already match `ConflictInfo` field-for-field
 *   (the backend formats them that way on purpose) and pass through as-is.
 * - `leave_conflict` rows are reshaped: the leave row's own id stands in for
 *   `event_id`, the leave type becomes the title, and the leave's date range
 *   becomes the time range. Pass `LEAVE_CONFLICT_MESSAGE` as the dialog's
 *   `message` — a leave block is not an overlapping event and shouldn't be
 *   described as one.
 * - `hour_cap_exceeded` and `skill_mismatch` are not date- or event-shaped and
 *   yield `[]`; render them with `HourCapBanner` / `SkillMismatchNotice`.
 */
// ── ERP-516 — Employee Schedule Alerts (Over-Scheduling) ────────────────────
// A manager's inbox for `hour_cap_exceeded` breaches that were allowed
// through via `force`/`allow_overtime` — over-scheduling is always tracked
// even when the assignment itself is allowed to proceed. Legacy parity: the
// `facility_reservation` module's Over-Scheduling Alerts list.

export type AlertType = "daily_exceeded" | "weekly_exceeded";
export type AlertState = "new" | "notified" | "acknowledged" | "resolved";

export const ALERT_STATE_LABELS: Record<AlertState, string> = {
  new: "New",
  notified: "Notified",
  acknowledged: "Acknowledged",
  resolved: "Resolved",
};

export const ALERT_TYPE_LABELS: Record<AlertType, string> = {
  daily_exceeded: "Daily cap exceeded",
  weekly_exceeded: "Weekly cap exceeded",
};

export interface AlertResponse {
  id: string;
  employee_user_id: string;
  employee_name: string;
  manager_user_id: string | null;
  manager_name: string | null;
  calendar_event_id: string | null;
  alert_type: AlertType;
  scheduled_hours: string;
  max_hours: string;
  week_start_date: string;
  state: AlertState;
  created_at: string;
}

export interface GetAlertsParams {
  state?: AlertState;
  /** Facility Manager/Admin only — ignored (scoped to the caller) for anyone else. */
  manager_user_id?: string;
  /** Employee or manager name. */
  q?: string;
}

export function getAlerts(params: GetAlertsParams = {}): Promise<AlertResponse[]> {
  const qs = new URLSearchParams();
  if (params.state) qs.set("state", params.state);
  if (params.manager_user_id) qs.set("manager_user_id", params.manager_user_id);
  if (params.q) qs.set("q", params.q);
  const query = qs.toString();
  return apiClient.get<AlertResponse[]>(`/facility/alerts${query ? `?${query}` : ""}`);
}

export function getAlert(id: string): Promise<AlertResponse> {
  return apiClient.get<AlertResponse>(`/facility/alerts/${id}`);
}

/** Valid transitions: notified -> acknowledged -> resolved (new -> notified
 * happens automatically server-side when the alert is created). */
export function updateAlertState(id: string, state: AlertState): Promise<AlertResponse> {
  return apiClient.patch<AlertResponse>(`/facility/alerts/${id}`, { state });
}

export function normalizeFacilityConflicts(code: string, raw: unknown[]): ConflictInfo[] {
  if (code === "calendar_conflict") {
    return (raw as ConflictInfo[]).filter((c) => !!c && !!c.start_at && !!c.end_at);
  }
  if (code === "leave_conflict") {
    return (raw as LeaveConflictInfo[])
      .filter((l) => !!l && !!l.start_date && !!l.end_date)
      .map((l) => ({
        user_id: l.user_id ?? "",
        user_email: null,
        user_name: l.user_name ?? null,
        event_id: l.leave_id,
        event_title: `Approved leave — ${l.leave_type}`,
        start_at: `${l.start_date}T00:00:00`,
        end_at: `${l.end_date}T00:00:00`,
      }));
  }
  return [];
}
