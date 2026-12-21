/**
 * Phase 15e: a school's support access switch, its exports, and leaving a
 * support session from the header.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";

import { ExportList, SupportAccess } from "@/components/tenants/SchoolData";
import { SchoolStateChip } from "@/components/tenants/SchoolStateChip";
import type { MySubscription, SchoolExport } from "@/lib/tenants";

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDate: (iso: string) => `d:${iso}`, formatDateTime: (iso: string) => `t:${iso}` }),
}));

let mockUser: Record<string, unknown> = {};
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: mockUser, accessToken: "t" } }),
}));

jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

const mockSave = jest.fn();
jest.mock("@/components/exams/files", () => ({
  saveBlob: (blob: Blob, name: string) => mockSave(blob, name),
}));

const mockLeave = jest.fn();
jest.mock("@/lib/support-session", () => ({
  ...jest.requireActual("@/lib/support-session"),
  leaveSupportSession: () => mockLeave(),
}));

const mockOn = jest.fn();
const mockOff = jest.fn();
jest.mock("@/lib/tenants", () => ({
  ...jest.requireActual("@/lib/tenants"),
  turnSupportOn: () => mockOn(),
  turnSupportOff: () => mockOff(),
}));

function sub(over: Partial<MySubscription>): MySubscription {
  return {
    state: "active",
    state_label: "Active",
    state_reason: null,
    covered_until: null,
    days_left: null,
    plan: null,
    next_plan: null,
    usage: { students: 0, staff: 1, storage_mb: "0", max_students: null, max_staff: null, max_storage_mb: null },
    support_until: null,
    events: [],
    invoices: [],
    plans: [],
    can_pay_online: false,
    bank_details: null,
    exports: [],
    closed_at: null,
    delete_after: null,
    ...over,
  };
}

function exp(over: Partial<SchoolExport>): SchoolExport {
  return {
    id: "e-1",
    state: "ready",
    requested_by_name: "Ama Mensah",
    created_at: "2026-12-20T09:00:00Z",
    finished_at: "2026-12-20T09:01:00Z",
    expires_at: "2026-12-27T09:01:00Z",
    size: 3 * 1024 * 1024,
    can_download: true,
    ...over,
  };
}

beforeEach(() => jest.clearAllMocks());

describe("SupportAccess", () => {
  it("asks before turning support access on", async () => {
    mockOn.mockResolvedValue(sub({ support_until: "2026-12-21T09:00:00Z" }));
    render(<SupportAccess sub={sub({})} />);
    expect(screen.getByText("Off.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Allow support access for 24 hours" }));
    expect(mockOn).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Allow for 24 hours" }));
    await waitFor(() => expect(mockOn).toHaveBeenCalled());
  });

  it("turns it off at once", async () => {
    mockOff.mockResolvedValue(sub({}));
    render(<SupportAccess sub={sub({ support_until: "2026-12-21T09:00:00Z" })} />);
    expect(screen.getByText("On until t:2026-12-21T09:00:00Z.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Turn off now" }));
    await waitFor(() => expect(mockOff).toHaveBeenCalled());
  });
});

describe("ExportList", () => {
  it("downloads a ready export under a dated name", async () => {
    const blob = new Blob(["zip"]);
    const fetchFile = jest.fn().mockResolvedValue(blob);
    render(<ExportList exports={[exp({})]} fetchFile={fetchFile} fileStem="hilltop" />);
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("3.0 MB")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Download/ }));
    await waitFor(() => expect(mockSave).toHaveBeenCalledWith(blob, "hilltop-export-2026-12-20.zip"));
    expect(fetchFile).toHaveBeenCalledWith("e-1");
  });

  it("offers nothing to download while it is made or after it expires", () => {
    render(
      <ExportList
        exports={[
          exp({ id: "a", state: "running", can_download: false, finished_at: null }),
          exp({ id: "b", state: "expired", can_download: false }),
        ]}
        fetchFile={jest.fn()}
        fileStem="s"
      />,
    );
    expect(screen.getByText("Being made")).toBeInTheDocument();
    expect(screen.getByText("Expired")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Download/ })).not.toBeInTheDocument();
  });

  it("says when there are none", () => {
    render(<ExportList exports={[]} fetchFile={jest.fn()} fileStem="s" />);
    expect(screen.getByText("No exports yet.")).toBeInTheDocument();
  });
});

describe("leaving a support session", () => {
  it("is offered beside the support chip", () => {
    mockUser = {
      is_admin: true,
      school: { state: "active", state_label: "Active", support_session: true, support_until: null },
    };
    render(<SchoolStateChip />);
    fireEvent.click(screen.getByRole("button", { name: /Leave/ }));
    expect(mockLeave).toHaveBeenCalled();
  });
});
