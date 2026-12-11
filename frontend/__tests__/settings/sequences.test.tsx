/**
 * The Sequence Numbers admin screen used to call `GET /sequences` with no
 * scope at all, so every tenant's rows came back interleaved — the
 * "duplicates" the backend fix (`list_sequences` now reads the caller's own
 * company from the session) actually addresses. This file covers what's
 * left for the frontend to get right: the new search field, now that the
 * list is finally just one tenant's own rows.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import SequencesPage from "@/app/(dashboard)/settings/sequences/page";

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
  },
}));

import { apiClient } from "@/lib/api-client";

function sequence(overrides: Record<string, unknown> = {}) {
  return {
    id: `seq-${Math.random()}`,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    name: "Custom",
    code: null,
    implementation: "no_gap",
    active: true,
    prefix: "",
    suffix: "",
    number_next: 1,
    number_increment: 1,
    padding: 5,
    company_id: "company-1",
    restart_number: "false",
    db_sequence_name: null,
    next_number_formatted_preview: "00001",
    ...overrides,
  };
}

const get = apiClient.get as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  get.mockResolvedValue([
    sequence({ id: "seq-po", code: "po", prefix: "PO" }),
    sequence({ id: "seq-so", code: "so", prefix: "SO" }),
    sequence({ id: "seq-custom", name: "Batch Report Numbers", prefix: "BR-" }),
  ]);
});

describe("Sequence Numbers — search", () => {
  it("shows every row with nothing typed", async () => {
    render(<SequencesPage />);
    expect(await screen.findByText("Purchase Orders")).toBeInTheDocument();
    expect(screen.getByText("Sales Orders")).toBeInTheDocument();
    expect(screen.getByText("Batch Report Numbers")).toBeInTheDocument();
  });

  it("narrows to rows matching the document type", async () => {
    render(<SequencesPage />);
    await screen.findByText("Purchase Orders");

    fireEvent.change(screen.getByLabelText(/search sequences/i), {
      target: { value: "sales" },
    });

    expect(screen.getByText("Sales Orders")).toBeInTheDocument();
    expect(screen.queryByText("Purchase Orders")).not.toBeInTheDocument();
    expect(screen.queryByText("Batch Report Numbers")).not.toBeInTheDocument();
  });

  it("matches on prefix too, not just the document type label", async () => {
    render(<SequencesPage />);
    await screen.findByText("Purchase Orders");

    fireEvent.change(screen.getByLabelText(/search sequences/i), {
      target: { value: "br-" },
    });

    expect(screen.getByText("Batch Report Numbers")).toBeInTheDocument();
    expect(screen.queryByText("Purchase Orders")).not.toBeInTheDocument();
  });

  it("says nothing matches, rather than showing an empty table silently", async () => {
    render(<SequencesPage />);
    await screen.findByText("Purchase Orders");

    fireEvent.change(screen.getByLabelText(/search sequences/i), {
      target: { value: "nothing matches this" },
    });

    await waitFor(() =>
      expect(screen.getByText(/no sequences match your search/i)).toBeInTheDocument(),
    );
  });
});

describe("Sequence Numbers — code column", () => {
  it("shows each sequence's code in its own column", async () => {
    render(<SequencesPage />);
    expect(await screen.findByText("po")).toBeInTheDocument();
    expect(screen.getByText("so")).toBeInTheDocument();
  });

  it("renders a sequence with no code as a dash, not blank", async () => {
    render(<SequencesPage />);
    const row = (await screen.findByText("Batch Report Numbers")).closest("tr")!;
    expect(within(row).getByText("—")).toBeInTheDocument();
  });

  it("shows the code while editing, but disabled — it is fixed once a sequence exists", async () => {
    render(<SequencesPage />);
    const row = (await screen.findByText("Purchase Orders")).closest("tr")!;
    const [editButton] = within(row).getAllByRole("button");
    fireEvent.click(editButton);

    const codeField = screen.getByDisplayValue("po") as HTMLInputElement;
    expect(codeField).toBeDisabled();
  });
});

describe("Sequence Numbers — restart number", () => {
  it("shows a label, not the raw enum value, for each row", async () => {
    get.mockResolvedValue([
      sequence({ id: "seq-po", code: "po", prefix: "PO", restart_number: "false" }),
      sequence({ id: "seq-yr", name: "Yearly Thing", restart_number: "yearly" }),
    ]);
    render(<SequencesPage />);

    expect(await screen.findByText("Never")).toBeInTheDocument();
    expect(screen.getByText("Yearly")).toBeInTheDocument();
    expect(screen.queryByText("false")).not.toBeInTheDocument();
    expect(screen.queryByText("yearly")).not.toBeInTheDocument();
  });

  it("lets an admin change the restart period and saves it", async () => {
    const patch = apiClient.patch as jest.Mock;
    patch.mockResolvedValue(
      sequence({ id: "seq-po", code: "po", prefix: "PO", restart_number: "daily" }),
    );
    render(<SequencesPage />);
    const row = (await screen.findByText("Purchase Orders")).closest("tr")!;
    const [editButton] = within(row).getAllByRole("button");
    fireEvent.click(editButton);

    fireEvent.change(screen.getByLabelText(/restart number/i), {
      target: { value: "daily" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith("/sequences/seq-po", { restart_number: "daily" }),
    );
  });
});

describe("Sequence Numbers — create dialog", () => {
  it("defaults a new sequence to never restart, and sends the chosen period", async () => {
    const post = apiClient.post as jest.Mock;
    post.mockResolvedValue(sequence({ id: "seq-new", restart_number: "monthly" }));
    render(<SequencesPage />);
    await screen.findByText("Purchase Orders");

    fireEvent.click(screen.getByRole("button", { name: /new sequence/i }));
    expect(screen.getByLabelText(/restart number/i)).toHaveValue("false");

    fireEvent.change(screen.getByPlaceholderText(/custom order numbers/i), {
      target: { value: "New One" },
    });
    fireEvent.change(screen.getByLabelText(/restart number/i), {
      target: { value: "monthly" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^create$/i }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        "/sequences/",
        expect.objectContaining({ restart_number: "monthly" }),
      ),
    );
  });
});
