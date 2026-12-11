import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { AnimalHeaderForm } from "@/app/(dashboard)/tests/components/AnimalHeaderForm";
import type { TestSystem } from "@/lib/test-management";

/**
 * Which animal a record IS, on screen (the edit mode of the header form).
 *
 * Odoo's `change_id` locked seven identity fields for everyone and let a super
 * user unlock them for one edit. Here it is the `amend_identity` verb, and the
 * form has to show the lock rather than simply refusing on save — a vet who
 * finds out at the save button has already retyped the form.
 *
 * Locked fields are DISABLED, not hidden. `toBeDisabled` is the assertion that
 * matters; `toBeInTheDocument` would pass against a field that was rendered
 * fully editable.
 */

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/hr", () => ({
  getSpeciesList: jest.fn(async () => []),
  createSpecies: jest.fn(),
}));
jest.mock("@/lib/partners", () => ({
  getPartners: jest.fn(async () => ({ items: [], total: 0 })),
}));
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getStrains: jest.fn(async () => []),
  getClientOptions: jest.fn(async () => [{ id: "v1", name: "Marshall BioResources" }]),
  updateTestSystem: jest.fn(),
}));

const withPermissions = (permissions: string[]) => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "test_management", permissions }],
    },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

const ANIMAL: TestSystem = {
  id: "a1",
  name: "TS00042",
  species: { id: "s1", name: "Beagle Dog" },
  strain: { id: "st1", name: "Beagle" },
  sex: "female",
  date_of_birth: "2024-01-01",
  date_of_arrival: "2024-03-01",
  date_of_death: null,
  chip_id: "985141000000001",
  is_active: true,
  age_years: 2,
  age_months: 6,
  current_weight_grams: "12500",
  is_alive: true,
  is_available: true,
  unavailable_reason: null,
  vendor: { id: "v1", name: "Marshall BioResources" },
  po_number: "PO-00417",
  status: null,
  location: null,
  weight_unit: "kilograms",
  body_weight_percent_change: null,
  maternal_chip_id: null,
  paternal_chip_id: null,
  born_in_house: null,
  times_bled: 0,
  is_protein_dosed: null,
  is_surgery_attempted: null,
  temperament: null,
  additional_notes: null,
  times_dosed: 0,
  highest_pain_category: null,
  last_physical_on: null,
  physical_due_on: null,
  next_vaccination_due_on: null,
  next_due_on: null,
  next_due_label: null,
};

const MANAGER = ["read", "create", "update", "configure", "review_exam", "archive"];
const ADMIN = [...MANAGER, "delete", "amend_identity"];

describe("the identity lock on the edit form", () => {
  it("disables the ID number for somebody without amend_identity", () => {
    mockUseAuth.mockReturnValue(withPermissions(MANAGER));
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);
    expect(screen.getByLabelText(/ID number/)).toBeDisabled();
  });

  it("still shows the locked value rather than hiding the field", () => {
    // A vet who cannot change the species still needs to read it, and a field
    // that vanishes for some people is a field they go looking for.
    mockUseAuth.mockReturnValue(withPermissions(MANAGER));
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);
    expect(screen.getByLabelText(/Species/)).toHaveValue("Beagle Dog");
  });

  it("marks each locked field with a lock, in the same box as the create form", () => {
    // The explanation sits in the page header (TestSystemDetailContent), so
    // the form itself looks exactly as it does when creating.
    mockUseAuth.mockReturnValue(withPermissions(MANAGER));
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);
    for (const label of [/^ID number/, /^Species/, /^Sex/, /^Date of birth/]) {
      expect(screen.getByLabelText(label)).toBeDisabled();
    }
    expect(screen.queryByText(/Everything else here is yours to edit/)).not.toBeInTheDocument();
  });

  it("leaves the running record editable for that same person", () => {
    // The whole point of the split: recording a death is routine work.
    mockUseAuth.mockReturnValue(withPermissions(MANAGER));
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);
    expect(screen.getByLabelText(/Date of death/)).toBeEnabled();
    // Anchored: Maternal and Paternal Chip ID also match a bare /Chip ID/.
    expect(screen.getByLabelText(/^Chip ID/)).toBeEnabled();
    expect(screen.getByLabelText(/Maternal Chip ID/)).toBeEnabled();
    expect(screen.getByLabelText(/^Current Status/)).toBeEnabled();
    expect(screen.getByLabelText(/^Location/)).toBeEnabled();
    expect(screen.getByLabelText(/Notes/)).toBeEnabled();
  });

  it("unlocks the identity for somebody holding amend_identity", () => {
    mockUseAuth.mockReturnValue(withPermissions(ADMIN));
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);
    expect(screen.getByLabelText(/ID number/)).toBeEnabled();
    expect(screen.getByLabelText(/Species/)).toBeEnabled();
    // And the explanation is gone — a notice that is always on screen stops
    // being read.
    expect(
      screen.queryByText(/Everything else here is yours to edit/),
    ).not.toBeInTheDocument();
  });
});

describe("the fields this form no longer shows", () => {
  // The users removed protein dosed and surgery attempted. (Strain is back,
  // QA 2026-10-12; date of arrival, supplier and PO number are back, user
  // feedback 2026-11-18.) Archive is a button beside Edit now (qa-archive).
  // Each one is asserted absent, so one creeping back is a failure, not a
  // surprise.
  it.each([
    /Protein dosed/i,
    /Surgery attempted/i,
    /^Vendor/,
    /^Archive/,
  ])("does not show %s", (label) => {
    mockUseAuth.mockReturnValue(withPermissions(ADMIN));
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);
    expect(screen.queryByLabelText(label)).not.toBeInTheDocument();
  });

  it("leaves them out of the save, so the record keeps what it holds", async () => {
    // A hidden field the form still sent would rewrite the stored value with
    // whatever the draft held.
    const { updateTestSystem } = jest.requireMock("@/lib/test-management");
    updateTestSystem.mockResolvedValue(ANIMAL);
    mockUseAuth.mockReturnValue(withPermissions(ADMIN));
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateTestSystem).toHaveBeenCalled());

    const [, body] = updateTestSystem.mock.calls[0];
    for (const hidden of [
      "is_protein_dosed",
      "is_surgery_attempted",
      "is_active",
    ]) {
      expect(body).not.toHaveProperty(hidden);
    }
    // And the running record it does show still goes.
    expect(body).toHaveProperty("chip_id", "985141000000001");
  });
});

describe("date of arrival, supplier and PO number", () => {
  // Back on the form (user feedback, 2026-11-18).
  it("sends all three back as the record holds them", async () => {
    const { updateTestSystem } = jest.requireMock("@/lib/test-management");
    updateTestSystem.mockClear();
    updateTestSystem.mockResolvedValue(ANIMAL);
    mockUseAuth.mockReturnValue(withPermissions(ADMIN));
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);

    expect(screen.getByLabelText(/Date of arrival/i)).toHaveValue("2024-03-01");
    expect(screen.getByLabelText(/PO number/i)).toHaveValue("PO-00417");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateTestSystem).toHaveBeenCalled());

    const [, body] = updateTestSystem.mock.calls[0];
    expect(body).toMatchObject({
      date_of_arrival: "2024-03-01",
      vendor_id: "v1",
      po_number: "PO-00417",
    });
  });

  it("locks a recorded arrival date and supplier without amend identity, never the PO number", () => {
    mockUseAuth.mockReturnValue(
      withPermissions(ADMIN.filter((p: string) => p !== "amend_identity")),
    );
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);

    expect(screen.getByLabelText(/Date of arrival/i)).toBeDisabled();
    // The supplier is shown by name, as a locked picker is.
    expect(screen.getByDisplayValue("Marshall BioResources")).toBeDisabled();
    // A typo in a PO number is put right by whoever made it.
    expect(screen.getByLabelText(/PO number/i)).toBeEnabled();
  });

  it("leaves a blank arrival date open to anyone who can edit", () => {
    mockUseAuth.mockReturnValue(
      withPermissions(ADMIN.filter((p: string) => p !== "amend_identity")),
    );
    render(
      <AnimalHeaderForm
        animal={{ ...ANIMAL, date_of_arrival: null }}
        onSaved={jest.fn()}
        onCancel={jest.fn()}
      />,
    );
    expect(screen.getByLabelText(/Date of arrival/i)).toBeEnabled();
  });
});
