/**
 * The animal-order form: picking the study fills species, strain, duration,
 * director and study start, as Odoo's onchange did; an order needs at least
 * one animal; once the item request exists only the Animal Orderer's part
 * (request number, room, scheduled arrival) is sent. That part is on the form
 * new and saved alike, as on Odoo's one form: filled by an Animal Orderer,
 * read by everyone else (Nii, 2026-10-22: "match odoo, so they are readonly").
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AnimalOrderFormContent } from "@/app/(dashboard)/supply/components/AnimalOrderFormContent";
import * as supply from "@/lib/supply-ordering";

jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  lookupStudies: jest.fn(),
  fetchStudyAnimalDefaults: jest.fn(),
  createAnimalOrder: jest.fn(),
  updateAnimalOrder: jest.fn(),
  fetchAnimalOrder: jest.fn(),
  lookupCharacteristics: jest.fn(async () => ["200 - 250 g", "JVC"]),
  lookupPeople: jest.fn(async () => []),
  lookupSpecies: jest.fn(async () => []),
  lookupStrains: jest.fn(async () => []),
  lookupDurations: jest.fn(async () => []),
  lookupRooms: jest.fn(async () => []),
  addStrain: jest.fn(),
}));

const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, back: jest.fn() }),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDate: (iso: string) => iso, formatDateTime: (iso: string) => iso }),
}));

let permissions: string[] = ["read", "create", "update"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "user-1", is_admin: false, groups: [{ app_name: "supply_ordering", permissions }] },
    },
  }),
}));

const lookupStudies = supply.lookupStudies as jest.Mock;
const fetchStudyAnimalDefaults = supply.fetchStudyAnimalDefaults as jest.Mock;
const createAnimalOrder = supply.createAnimalOrder as jest.Mock;
const updateAnimalOrder = supply.updateAnimalOrder as jest.Mock;
const fetchAnimalOrder = supply.fetchAnimalOrder as jest.Mock;
const addStrain = supply.addStrain as jest.Mock;

function inDays(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
}

beforeEach(() => {
  jest.clearAllMocks();
  permissions = ["read", "create", "update"];
  lookupStudies.mockResolvedValue([
    { id: "s1", study_number: "1126-0042", title: "28-day oral toxicity in rats" },
  ]);
  fetchStudyAnimalDefaults.mockResolvedValue({
    study_id: "s1",
    study_number: "1126-0042",
    title: "28-day oral toxicity in rats",
    is_glp: true,
    study_director: { id: "u1", label: "Dana Director" },
    species: { id: "sp1", label: "Rat" },
    strain: { id: "st1", label: "Sprague-Dawley" },
    duration: { id: "d1", label: "4 weeks" },
    date_study_start: inDays(30),
  });
  createAnimalOrder.mockResolvedValue({ id: "a1" });
  updateAnimalOrder.mockResolvedValue({ id: "a1" });
});

async function pickStudy() {
  fireEvent.change(screen.getByPlaceholderText("Search studies by number or title…"), {
    target: { value: "1126" },
  });
  fireEvent.click(await screen.findByRole("button", { name: /1126-0042/ }));
}

it("fills species, strain, duration, director and study start from the study, then submits", async () => {
  render(<AnimalOrderFormContent />);
  await pickStudy();

  expect(await screen.findByText(/Filled from 1126-0042: species, strain, duration, director, study start/)).toBeInTheDocument();
  expect(screen.getByText("GLP")).toBeInTheDocument();
  expect(screen.getByText("Rat")).toBeInTheDocument();
  expect(screen.getByText("Sprague-Dawley")).toBeInTheDocument();
  expect(screen.getByText("Dana Director")).toBeInTheDocument();
  expect(screen.getByLabelText(/^Study start/)).toHaveValue(inDays(30));

  fireEvent.change(screen.getByLabelText(/^Male count/), { target: { value: "6" } });
  const tags = screen.getByLabelText(/^Male characteristics/);
  fireEvent.change(tags, { target: { value: "200 - 250 g" } });
  fireEvent.keyDown(tags, { key: "Enter" });
  fireEvent.change(tags, { target: { value: "JVC" } });
  fireEvent.keyDown(tags, { key: "Enter" });
  fireEvent.change(screen.getByLabelText(/^Date needed/), { target: { value: inDays(14) } });
  fireEvent.click(screen.getByRole("button", { name: "Submit animal order" }));

  await waitFor(() => expect(createAnimalOrder).toHaveBeenCalled());
  expect(createAnimalOrder).toHaveBeenCalledWith(
    expect.objectContaining({
      study_id: "s1",
      study_director_id: "u1",
      species_id: "sp1",
      strain_id: "st1",
      duration_id: "d1",
      male_count: 6,
      female_count: 0,
      male_characteristics: ["200 - 250 g", "JVC"],
      date_needed: inDays(14),
      date_study_start: inDays(30),
    }),
  );
  await waitFor(() => expect(push).toHaveBeenCalledWith("/supply/animal-orders/a1"));
});

it("refuses an order for no animals before asking the server", async () => {
  render(<AnimalOrderFormContent />);
  await pickStudy();
  await screen.findByText("Sprague-Dawley");
  fireEvent.change(screen.getByLabelText(/^Date needed/), { target: { value: inDays(14) } });
  fireEvent.click(screen.getByRole("button", { name: "Submit animal order" }));
  expect(await screen.findByText("Order at least one animal.")).toBeInTheDocument();
  expect(createAnimalOrder).not.toHaveBeenCalled();
});

it("once the request is raised, sends only the Animal Orderer's part", async () => {
  fetchAnimalOrder.mockResolvedValue({
    id: "a1",
    study_id: "s1",
    study_number: "1126-0042",
    study_title: "28-day oral toxicity in rats",
    is_glp: true,
    study_director_id: "u1",
    study_director_name: "Dana Director",
    species_id: "sp1",
    species_label: "Rat",
    strain_id: "st1",
    strain_label: "Sprague-Dawley",
    male_count: 6,
    female_count: 0,
    male_characteristics: ["JVC"],
    female_characteristics: [],
    duration_id: null,
    duration_label: null,
    date_needed: inDays(-2),
    date_release: null,
    date_study_start: null,
    request_number: null,
    room_id: null,
    room_name: null,
    date_scheduled_arrival: null,
    item_request_id: "r1",
    item_request_name: "IR00007",
    vendor_name: null,
    purchase_order_name: null,
    animal_orderer_name: "Avery Orderer",
    item_request_created_at: null,
    created_by_name: "Dana Director",
    created_at: null,
    state: "pending_approval",
    status_label: "Pending Management Approval",
    can_edit: false,
    can_edit_orderer: true,
    can_raise_request: false,
    can_delete: false,
  });
  permissions = ["read", "create", "update", "animal_order"];
  render(<AnimalOrderFormContent orderId="a1" />);
  expect(await screen.findByText(/Item request IR00007 is raised/)).toBeInTheDocument();
  expect(screen.getByLabelText(/^Male count/)).toBeDisabled();

  fireEvent.change(screen.getByLabelText(/^Request number/), { target: { value: "AR-0007" } });
  fireEvent.change(screen.getByLabelText(/^Scheduled arrival/), { target: { value: inDays(10) } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(updateAnimalOrder).toHaveBeenCalled());
  expect(updateAnimalOrder).toHaveBeenCalledWith("a1", {
    request_number: "AR-0007",
    room_id: null,
    date_scheduled_arrival: inDays(10),
  });
});

async function fillAndSubmit() {
  await pickStudy();
  await screen.findByText("Sprague-Dawley");
  fireEvent.change(screen.getByLabelText(/^Male count/), { target: { value: "6" } });
  fireEvent.change(screen.getByLabelText(/^Date needed/), { target: { value: inDays(14) } });
}

it("shows a new order's Animal Orderer part to an Animal Orderer to fill, and sends it", async () => {
  permissions = ["read", "create", "update", "animal_order"];
  render(<AnimalOrderFormContent />);
  await fillAndSubmit();

  fireEvent.change(screen.getByLabelText(/^Request number/), { target: { value: "AR-0008" } });
  fireEvent.change(screen.getByLabelText(/^Scheduled arrival/), { target: { value: inDays(12) } });
  fireEvent.click(screen.getByRole("button", { name: "Submit animal order" }));

  await waitFor(() => expect(createAnimalOrder).toHaveBeenCalled());
  expect(createAnimalOrder).toHaveBeenCalledWith(
    expect.objectContaining({ request_number: "AR-0008", room_id: null, date_scheduled_arrival: inDays(12) }),
  );
});

it("shows it read-only to everyone else, and sends none of it", async () => {
  render(<AnimalOrderFormContent />);
  expect(screen.getByRole("heading", { name: "Animal Orderer" })).toBeInTheDocument();
  expect(screen.queryByLabelText(/^Request number/)).not.toBeInTheDocument();
  expect(screen.queryByLabelText(/^Scheduled arrival/)).not.toBeInTheDocument();
  expect(screen.getByText("Request number")).toBeInTheDocument();

  await fillAndSubmit();
  fireEvent.click(screen.getByRole("button", { name: "Submit animal order" }));

  await waitFor(() => expect(createAnimalOrder).toHaveBeenCalled());
  const sent = createAnimalOrder.mock.calls[0][0];
  expect(sent).not.toHaveProperty("request_number");
  expect(sent).not.toHaveProperty("room_id");
  expect(sent).not.toHaveProperty("date_scheduled_arrival");
});

it("reads a saved order's Animal Orderer part to someone who cannot change it", async () => {
  fetchAnimalOrder.mockResolvedValue({
    id: "a1",
    study_id: "s1",
    study_number: "1126-0042",
    study_title: "28-day oral toxicity in rats",
    is_glp: true,
    study_director_id: "u1",
    study_director_name: "Dana Director",
    species_id: "sp1",
    species_label: "Rat",
    strain_id: "st1",
    strain_label: "Sprague-Dawley",
    male_count: 6,
    female_count: 0,
    male_characteristics: [],
    female_characteristics: [],
    duration_id: null,
    duration_label: null,
    date_needed: inDays(14),
    date_release: null,
    date_study_start: null,
    request_number: "AR-0007",
    room_id: "rm1",
    room_name: "Room 12",
    date_scheduled_arrival: inDays(12),
    item_request_id: null,
    item_request_name: null,
    vendor_name: null,
    purchase_order_name: null,
    animal_orderer_name: null,
    item_request_created_at: null,
    created_by_name: "Dana Director",
    created_at: null,
    state: "submitted",
    status_label: "Submitted by Study Director",
    can_edit: true,
    can_edit_orderer: false,
    can_raise_request: false,
    can_delete: false,
  });
  render(<AnimalOrderFormContent orderId="a1" />);

  expect(await screen.findByText("AR-0007")).toBeInTheDocument();
  expect(screen.getByText("Room 12")).toBeInTheDocument();
  expect(screen.getByText(inDays(12))).toBeInTheDocument();
  expect(screen.queryByLabelText(/^Request number/)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(updateAnimalOrder).toHaveBeenCalled());
  expect(updateAnimalOrder.mock.calls[0][1]).not.toHaveProperty("request_number");
});

// Nii, 2026-10-11: "a plus icon that allows user to add strain". Projects
// has no strain screen; the study here has a species and no strain yet.
it("adds a strain from the plus beside the strain field and picks it", async () => {
  fetchStudyAnimalDefaults.mockResolvedValue({
    study_id: "s1",
    study_number: "1126-0042",
    title: "28-day oral toxicity in rats",
    is_glp: false,
    study_director: null,
    species: { id: "sp1", label: "Rat" },
    strain: null,
    duration: null,
    date_study_start: null,
  });
  addStrain.mockResolvedValue({ id: "st9", label: "Wistar Han" });
  render(<AnimalOrderFormContent />);
  await pickStudy();
  await screen.findByText("Rat");

  fireEvent.click(screen.getByRole("button", { name: "Add a strain" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("Add a Rat strain")).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Add strain" }));
  expect(within(dialog).getByText("Name the strain.")).toBeInTheDocument();
  expect(addStrain).not.toHaveBeenCalled();
  fireEvent.change(within(dialog).getByLabelText(/^Strain name/), { target: { value: "Wistar Han" } });
  // The refusal goes as soon as a name is typed, not at the next press
  // (it stayed under the typed name; How-to Guide dry run, 2026-10-12).
  expect(within(dialog).queryByText("Name the strain.")).not.toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Add strain" }));

  await waitFor(() => expect(addStrain).toHaveBeenCalledWith("sp1", "Wistar Han"));
  expect(await screen.findByText("Wistar Han")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("keeps the plus off until a species is picked", () => {
  render(<AnimalOrderFormContent />);
  expect(screen.getByRole("button", { name: "Add a strain" })).toBeDisabled();
});
