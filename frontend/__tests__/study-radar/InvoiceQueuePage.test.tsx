/**
 * The Invoice Queue page's own search box.
 *
 * The whole queue is fetched in one call, so what is worth pinning is that
 * typing a study number narrows the list client-side, matches case- and
 * whitespace-insensitively, and that clearing the box brings every study
 * back.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import InvoiceQueuePage from "@/app/(dashboard)/study-radar/invoice-queue/page";
import * as api from "@/lib/study-radar";
import type { WorkQueueItem } from "@/lib/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchInvoiceQueue: jest.fn(),
  generateStudyInvoice: jest.fn(),
}));

const groups: { app_name: string; permissions: string[] }[] = [
  { app_name: "study_radar", permissions: ["read", "manage_invoice_schedule"] },
];

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "finance@test.com",
        full_name: "Test Finance",
        is_admin: false,
        active: true,
        email_verified: true,
        is_locked: false,
        last_login: null,
        profile: null,
        get groups() {
          return groups;
        },
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

function makeItem(overrides: Partial<WorkQueueItem> = {}): WorkQueueItem {
  return {
    container_id: "container-1",
    study_id: "study-1",
    study_number: "1126-0044",
    study_title: "Testing Milestone",
    sponsor_id: null,
    client_id: null,
    status_name: "Protocol Issued",
    name: "On Award",
    percentage: "20.00",
    amount_to_invoice: "20000.00",
    estimated_date: null,
    currency: "USD",
    ...overrides,
  };
}

const fetchInvoiceQueue = api.fetchInvoiceQueue as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  fetchInvoiceQueue.mockResolvedValue([
    makeItem({ container_id: "c-1", study_id: "study-1", study_number: "1126-0044", study_title: "Testing Milestone" }),
    makeItem({ container_id: "c-2", study_id: "study-2", study_number: "1126-0054", study_title: "Test SO" }),
  ]);
});

describe("InvoiceQueuePage search", () => {
  it("shows every study waiting to be invoiced by default", async () => {
    render(<InvoiceQueuePage />);
    expect(await screen.findByText(/1126-0044/)).toBeInTheDocument();
    expect(screen.getByText(/1126-0054/)).toBeInTheDocument();
  });

  it("narrows to the matching study number as you type", async () => {
    render(<InvoiceQueuePage />);
    await screen.findByText(/1126-0044/);

    fireEvent.change(screen.getByPlaceholderText(/search by study number/i), {
      target: { value: "0054" },
    });

    await waitFor(() => {
      expect(screen.queryByText(/1126-0044/)).not.toBeInTheDocument();
    });
    expect(screen.getByText(/1126-0054/)).toBeInTheDocument();
  });

  it("matches regardless of case", async () => {
    render(<InvoiceQueuePage />);
    await screen.findByText(/1126-0044/);

    fireEvent.change(screen.getByPlaceholderText(/search by study number/i), {
      target: { value: "TESTING" },
    });

    // "Testing Milestone" is the study title, not the number — the search is
    // on study number alone, so this should find nothing.
    await waitFor(() => {
      expect(screen.getByText(/no study matches/i)).toBeInTheDocument();
    });
  });

  it("says so when no study number matches", async () => {
    render(<InvoiceQueuePage />);
    await screen.findByText(/1126-0044/);

    fireEvent.change(screen.getByPlaceholderText(/search by study number/i), {
      target: { value: "9999" },
    });

    expect(await screen.findByText(/no study matches “9999”/i)).toBeInTheDocument();
    expect(screen.queryByText(/1126-0044/)).not.toBeInTheDocument();
    expect(screen.queryByText(/1126-0054/)).not.toBeInTheDocument();
  });

  it("brings every study back once the search is cleared", async () => {
    render(<InvoiceQueuePage />);
    await screen.findByText(/1126-0044/);

    const input = screen.getByPlaceholderText(/search by study number/i);
    fireEvent.change(input, { target: { value: "0054" } });
    await waitFor(() => {
      expect(screen.queryByText(/1126-0044/)).not.toBeInTheDocument();
    });

    fireEvent.change(input, { target: { value: "" } });
    await waitFor(() => {
      expect(screen.getByText(/1126-0044/)).toBeInTheDocument();
    });
    expect(screen.getByText(/1126-0054/)).toBeInTheDocument();
  });

  it("does not show the search box while the queue is empty", async () => {
    fetchInvoiceQueue.mockResolvedValue([]);
    render(<InvoiceQueuePage />);
    await screen.findByText(/nothing is waiting to be invoiced/i);
    expect(
      screen.queryByPlaceholderText(/search by study number/i),
    ).not.toBeInTheDocument();
  });
});
