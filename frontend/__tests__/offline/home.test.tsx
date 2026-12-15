/** The Offline home (/offline): every state of the device, setting it up,
 *  another person's device, removing its data, and the queue's actions. */

import { act, fireEvent, render, screen, waitFor, within } from "@/test-utils";
import OfflinePage from "@/app/(dashboard)/offline/page";
import type { DeviceProfile } from "@/lib/offline/device";
import type { OutboxSummary } from "@/lib/offline/outbox";
import type { OfflineSnapshot } from "@/lib/offline/use-offline";

// ── Mocks ─────────────────────────────────────────────────────────────────────

let mockSnapshot: OfflineSnapshot;
jest.mock("@/lib/offline/use-offline", () => ({ useOfflineState: () => mockSnapshot }));

type AuthStateMock =
  | { status: "authenticated"; user: { id: string; full_name: string | null; email: string; is_admin: boolean } }
  | { status: "offline"; user: { id: string; name: string } };
let mockAuthState: AuthStateMock;
const mockLockOffline = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: mockAuthState, lockOffline: mockLockOffline }),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    formatDate: (iso: string) => `D[${iso}]`,
    formatDateTime: (iso: string) => `T[${iso}]`,
  }),
}));

const mockSetUpDevice = jest.fn();
const mockWipeDevice = jest.fn();
const mockUnlockWithPin = jest.fn();
jest.mock("@/lib/offline/device", () => {
  const actual = jest.requireActual("@/lib/offline/device");
  return {
    ...actual,
    setUpDevice: (...a: unknown[]) => mockSetUpDevice(...a),
    wipeDevice: (...a: unknown[]) => mockWipeDevice(...a),
    unlockWithPin: (...a: unknown[]) => mockUnlockWithPin(...a),
  };
});

const mockGetSettings = jest.fn();
const mockDownload = jest.fn();
const mockSync = jest.fn();
jest.mock("@/lib/offline/sync", () => {
  const actual = jest.requireActual("@/lib/offline/sync");
  return {
    ...actual,
    getOfflineSettings: () => mockGetSettings(),
    downloadBundles: (...a: unknown[]) => mockDownload(...a),
    syncOutbox: (...a: unknown[]) => mockSync(...a),
  };
});

const mockReadBundle = jest.fn();
const mockReadLog = jest.fn();
const mockAppendLog = jest.fn();
jest.mock("@/lib/offline/store", () => ({
  readBundle: (...a: unknown[]) => mockReadBundle(...a),
  readLog: () => mockReadLog(),
  appendLog: (...a: unknown[]) => mockAppendLog(...a),
}));

const mockReadEntry = jest.fn();
const mockDiscard = jest.fn();
jest.mock("@/lib/offline/outbox", () => {
  const actual = jest.requireActual("@/lib/offline/outbox");
  return {
    ...actual,
    readEntry: (...a: unknown[]) => mockReadEntry(...a),
    discardEntry: (...a: unknown[]) => mockDiscard(...a),
  };
});

const mockLockDevice = jest.fn();
jest.mock("@/lib/offline/session", () => ({
  lockDevice: () => mockLockDevice(),
  isUnlocked: () => true,
  onOfflineChanged: () => () => {},
}));

let mockBundles: Record<string, unknown>;
jest.mock("@/lib/offline/use-bundle", () => ({
  useOfflineBundle: (name: string) => ({ data: mockBundles[name] ?? null, loading: false, error: null }),
}));

const mockToast = jest.fn();
jest.mock("@/lib/toast", () => ({ toast: (...a: unknown[]) => mockToast(...a) }));

const mockSheetRows = jest.fn();
const mockWriteFile = jest.fn();
jest.mock("xlsx", () => ({
  utils: {
    aoa_to_sheet: (rows: unknown[][]) => {
      mockSheetRows(rows);
      return {};
    },
    book_new: () => ({}),
    book_append_sheet: () => {},
  },
  writeFile: (...a: unknown[]) => mockWriteFile(...a),
}));

// ── Data ──────────────────────────────────────────────────────────────────────

const ME = { id: "u1", full_name: "Ama Mensah", email: "ama@school.test", is_admin: false };
const NOW = Date.parse("2026-12-15T09:00:00Z");

function profile(over: Partial<DeviceProfile> = {}): DeviceProfile {
  return {
    version: 1,
    userId: "u1",
    userName: "Ama Mensah",
    companyId: null,
    createdAt: "2026-12-01T08:00:00Z",
    scope: "mine",
    maxDays: 14,
    salt: "s",
    iterations: 1,
    wrappedKey: { iv: "i", ct: "c" } as DeviceProfile["wrappedKey"],
    failedTries: 0,
    lastSyncAt: "2026-12-14T16:00:00Z",
    downloadedAt: "2026-12-14T15:00:00Z",
    sizes: { school: 2048, attendance: 512_000, exams: 3 * 1024 * 1024 },
    ...over,
  };
}

function entry(over: Partial<OutboxSummary>): OutboxSummary {
  return {
    id: "register:c1:2026-12-10",
    kind: "register",
    state: "pending",
    userId: "u1",
    classId: "c1",
    className: "Primary 3A",
    date: "2026-12-10",
    classSubjectId: null,
    termId: null,
    subject: null,
    termName: null,
    createdAt: "2026-12-10T08:00:00Z",
    updatedAt: "2026-12-10T08:05:00Z",
    attempts: 0,
    ...over,
  };
}

const SCORES = (state: OutboxSummary["state"], id = `scores:cs1:t1:${state}`) =>
  entry({
    id,
    kind: "scores",
    state,
    date: null,
    classSubjectId: "cs1",
    termId: "t1",
    subject: "Mathematics",
    termName: "Term 1",
    updatedAt: "2026-12-11T10:00:00Z",
  });

function snapshot(over: Partial<OfflineSnapshot> = {}): OfflineSnapshot {
  const outbox = over.outbox ?? [];
  return {
    ready: true,
    supported: true,
    profile: null,
    unlocked: false,
    online: true,
    outbox,
    waiting: outbox.filter((e) => e.state === "pending" || e.state === "waiting_network").length,
    attention: outbox.filter((e) => ["conflict", "roster_changed", "locked", "refused"].includes(e.state)).length,
    ...over,
  };
}

const SCHOOL = { classes: [{ id: "c1" }, { id: "c2" }], students: new Array(30).fill({ id: "s" }) };
const EXAMS_SHEET = {
  class_subject_id: "cs1",
  term: { id: "t1", name: "Term 1" },
  assessments: [
    { id: "a1", name: "Class test 1" },
    { id: "a2", name: "End of term exam" },
  ],
  students: [
    { id: "st1", full_name: "Kwame Asante", student_number: "STU00001" },
    { id: "st2", full_name: "Abena Owusu", student_number: "STU00002" },
  ],
};

async function renderPage() {
  await act(async () => {
    render(<OfflinePage />);
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  jest.spyOn(Date, "now").mockReturnValue(NOW);
  mockAuthState = { status: "authenticated", user: ME };
  mockSnapshot = snapshot();
  mockBundles = { school: SCHOOL, exams: { sheets: [EXAMS_SHEET] } };
  mockGetSettings.mockResolvedValue({ offline_allowed: true, offline_max_days: 14 });
  mockReadLog.mockResolvedValue([]);
  mockAppendLog.mockResolvedValue(undefined);
  mockWipeDevice.mockResolvedValue(undefined);
  mockDiscard.mockResolvedValue(undefined);
});

afterEach(() => {
  jest.restoreAllMocks();
});

// ── States ────────────────────────────────────────────────────────────────────

describe("before the device is read, and where it can't keep data", () => {
  it("waits for the first read", async () => {
    mockSnapshot = snapshot({ ready: false });
    await renderPage();
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
  });

  it("says a browser that can't store data can't work offline", async () => {
    mockSnapshot = snapshot({ supported: false });
    await renderPage();
    expect(screen.getByText("Offline use isn't available here")).toBeInTheDocument();
    expect(mockGetSettings).not.toHaveBeenCalled();
  });
});

describe("a device not set up", () => {
  it("explains working offline and shows the form, My classes chosen", async () => {
    await renderPage();
    expect(await screen.findByText("What working offline gives you")).toBeInTheDocument();
    expect(screen.getByText("take registers;")).toBeInTheDocument();
    expect(screen.getByText("Ten wrong PINs in a row delete everything it keeps.")).toBeInTheDocument();
    expect(screen.getByText(/Signing out deletes the downloads/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /My classes/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /Whole school/ })).not.toBeChecked();
  });

  it("stops when the organisation has turned working offline off", async () => {
    mockGetSettings.mockResolvedValue({ offline_allowed: false, offline_max_days: 14 });
    await renderPage();
    expect(await screen.findByText(/Your organisation has turned off working offline/)).toBeInTheDocument();
    expect(screen.queryByLabelText("PIN")).not.toBeInTheDocument();
  });

  it("lists every PIN problem at once, under each field, and sets nothing up", async () => {
    await renderPage();
    const submit = await screen.findByRole("button", { name: "Set up and download" });
    await act(async () => {
      fireEvent.click(submit);
    });
    expect(screen.getByText("PIN is required.")).toBeInTheDocument();
    expect(screen.getByText("Confirm PIN is required.")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("PIN"), { target: { value: "123456" } });
    expect(screen.queryByText("PIN is required.")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Confirm PIN"), { target: { value: "654321" } });
    await act(async () => {
      fireEvent.click(submit);
    });
    expect(screen.getByText("PIN can't be a run of digits like 123456.")).toBeInTheDocument();
    expect(screen.getByText("The two PINs don't match.")).toBeInTheDocument();
    expect(screen.getByLabelText("PIN")).toHaveAttribute("aria-invalid", "true");
    expect(mockSetUpDevice).not.toHaveBeenCalled();
  });

  it("sets the device up, downloads, and reports what it kept and what it skipped", async () => {
    let finishDownload!: (v: unknown) => void;
    mockSetUpDevice.mockImplementation(async () => {
      // The profile appears as soon as the device is set up.
      mockSnapshot = snapshot({ profile: profile({ downloadedAt: null, lastSyncAt: null, sizes: {} }), unlocked: true });
      return mockSnapshot.profile;
    });
    mockDownload.mockReturnValue(new Promise((resolve) => (finishDownload = resolve)));
    await renderPage();
    fireEvent.click(await screen.findByRole("radio", { name: /Whole school/ }));
    fireEvent.change(screen.getByLabelText("PIN"), { target: { value: "blue river 7" } });
    fireEvent.change(screen.getByLabelText("Confirm PIN"), { target: { value: "blue river 7" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Set up and download" }));
    });

    expect(mockSetUpDevice).toHaveBeenCalledWith({
      userId: "u1",
      userName: "Ama Mensah",
      companyId: null,
      pin: "blue river 7",
      scope: "all",
      maxDays: 14,
    });
    expect(mockDownload).toHaveBeenCalledWith("all");
    // Still the form, pending, while it downloads.
    expect(screen.getByRole("button", { name: /Downloading/ })).toBeDisabled();

    mockSnapshot = snapshot({ profile: profile({ scope: "all" }), unlocked: true });
    await act(async () => {
      finishDownload({ skipped: ["exams"], classes: 2, students: 30, sheets: 0 });
    });
    expect(
      await screen.findByText(
        "This device is ready to work offline. Downloaded 2 classes, 30 students and 0 score sheets.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Score sheets weren't downloaded: you don't have access to Exams.")).toBeInTheDocument();
    expect(screen.getByText("What this device keeps")).toBeInTheDocument();
    expect(mockAppendLog).toHaveBeenCalledWith([
      expect.objectContaining({ kind: "download", title: "Download: Whole school" }),
    ]);
  });

  it("says when the device was set up but the download failed", async () => {
    mockSetUpDevice.mockImplementation(async () => {
      mockSnapshot = snapshot({ profile: profile({ downloadedAt: null, sizes: {} }), unlocked: true });
    });
    mockDownload.mockRejectedValue(new Error("Your organisation has turned off working offline."));
    await renderPage();
    fireEvent.change(await screen.findByLabelText("PIN"), { target: { value: "blue river 7" } });
    fireEvent.change(screen.getByLabelText("Confirm PIN"), { target: { value: "blue river 7" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Set up and download" }));
    });
    expect(
      await screen.findByText(/This device is set up, but the download failed: Your organisation has turned off/),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing downloaded is kept on this device.", { exact: false })).toBeInTheDocument();
  });

  it("keeps the form, with the error, when setting up fails", async () => {
    mockSetUpDevice.mockRejectedValue(new Error("This browser refused to create the key."));
    await renderPage();
    fireEvent.change(await screen.findByLabelText("PIN"), { target: { value: "blue river 7" } });
    fireEvent.change(screen.getByLabelText("Confirm PIN"), { target: { value: "blue river 7" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Set up and download" }));
    });
    expect(await screen.findByText("This browser refused to create the key.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Set up and download" })).toBeEnabled();
    expect(mockDownload).not.toHaveBeenCalled();
  });

  it("offline with nothing on the device, asks to connect", async () => {
    mockAuthState = { status: "offline", user: { id: "u1", name: "Ama Mensah" } };
    await renderPage();
    expect(screen.getByText("This device isn't set up for offline use")).toBeInTheDocument();
    expect(mockGetSettings).not.toHaveBeenCalled();
  });
});

describe("a device set up for someone else", () => {
  beforeEach(() => {
    mockSnapshot = snapshot({
      profile: profile({ userId: "u9", userName: "Kofi Boateng" }),
      outbox: [entry({ userId: "u9" }), SCORES("conflict")],
    });
  });

  it("says whose it is and how many of their changes wait", async () => {
    await renderPage();
    expect(screen.getByText("This device is set up for someone else")).toBeInTheDocument();
    expect(screen.getByText("Kofi Boateng")).toBeInTheDocument();
    expect(screen.getByText(/2 changes of theirs are waiting to be sent/)).toBeInTheDocument();
    expect(screen.queryByLabelText("PIN")).not.toBeInTheDocument();
  });

  it("removes the device's data only after a confirmation that says what is lost", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Remove this device's data" }));
    const dialog = screen.getByRole("dialog");
    expect(
      within(dialog).getByText(/2 changes Kofi Boateng hasn't sent yet are deleted with it and will be lost\./),
    ).toBeInTheDocument();
    expect(mockWipeDevice).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Remove data" }));
    });
    expect(mockWipeDevice).toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("removes nothing on Cancel", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Remove this device's data" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(mockWipeDevice).not.toHaveBeenCalled();
  });
});

describe("a locked device", () => {
  it("asks for the PIN and says what waits", async () => {
    mockSnapshot = snapshot({ profile: profile(), outbox: [entry({}), SCORES("pending"), SCORES("refused")] });
    mockUnlockWithPin.mockResolvedValue({ ok: false, reason: "wrong", triesLeft: 7 });
    await renderPage();
    expect(screen.getByText("Device locked")).toBeInTheDocument();
    expect(screen.getByText(/3 changes are waiting on this device/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("PIN"), { target: { value: "wrong pin" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Unlock" }));
    });
    expect(mockUnlockWithPin).toHaveBeenCalledWith("wrong pin");
    expect(screen.getByText("Wrong PIN.")).toBeInTheDocument();
  });
});

// ── Unlocked ──────────────────────────────────────────────────────────────────

describe("an unlocked device", () => {
  it("shows what it keeps: scope, counts, sizes and times", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true });
    await renderPage();
    const kept = screen.getByRole("region", { name: "What this device keeps" });
    const fact = (label: string) => within(kept).getByText(label).nextElementSibling?.textContent;
    expect(fact("Kept for")).toBe("My classes");
    expect(fact("Classes")).toBe("2");
    expect(fact("Students")).toBe("30");
    expect(fact("Score sheets")).toBe("1");
    expect(fact("Downloaded")).toBe("T[2026-12-14T15:00:00Z]");
    expect(fact("Last sync")).toBe("T[2026-12-14T16:00:00Z]");
    expect(within(kept).getByText("2 KB")).toBeInTheDocument();
    expect(within(kept).getByText("500 KB")).toBeInTheDocument();
    expect(within(kept).getByText("3.0 MB")).toBeInTheDocument();
    expect(screen.getByText("Nothing is waiting to be sent.")).toBeInTheDocument();
    expect(await screen.findByText("Nothing has been sent or downloaded on this device yet.")).toBeInTheDocument();
  });

  it("shows zeros when nothing is downloaded, and why it was deleted", async () => {
    mockBundles = {};
    mockSnapshot = snapshot({
      profile: profile({ downloadedAt: null, sizes: {}, lastSyncAt: "2026-11-20T09:00:00Z" }),
      unlocked: true,
    });
    await renderPage();
    expect(
      screen.getByText(/The downloads were deleted because this device went more than 14 days without syncing/),
    ).toBeInTheDocument();
    const kept = screen.getByRole("region", { name: "What this device keeps" });
    expect(within(kept).getByText("Classes").nextElementSibling).toHaveTextContent("0");
    expect(within(kept).getByText("Downloaded").nextElementSibling).toHaveTextContent("Not downloaded");
  });

  it("downloads again with the scope chosen again", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true });
    mockDownload.mockResolvedValue({ skipped: [], classes: 12, students: 400, sheets: 30 });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Download again" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("radio", { name: /My classes/ })).toBeChecked();
    fireEvent.click(within(dialog).getByRole("radio", { name: /Whole school/ }));
    await act(async () => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Download" }));
    });
    expect(mockDownload).toHaveBeenCalledWith("all");
    expect(await screen.findByText("Downloaded 12 classes, 400 students and 30 score sheets.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps a failed download's error inside the dialog", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true });
    mockDownload.mockRejectedValue(new TypeError("Failed to fetch"));
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Download again" }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Download" }));
    });
    expect(
      within(screen.getByRole("dialog")).getByText("Couldn't reach the server. Check the connection and try again."),
    ).toBeInTheDocument();
  });

  it("needs a connection to download or sync", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true, online: false, outbox: [entry({})] });
    await renderPage();
    expect(screen.getByRole("button", { name: "Download again" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Download again" })).toHaveAttribute("title", "Needs a connection");
    expect(screen.getByRole("button", { name: "Sync now" })).toBeDisabled();
    expect(screen.getByText(/need a connection and a signed-in session/)).toBeInTheDocument();
  });

  it("works with no connection (offline status): no download, Lock goes back to the PIN screen", async () => {
    mockAuthState = { status: "offline", user: { id: "u1", name: "Ama Mensah" } };
    mockSnapshot = snapshot({ profile: profile(), unlocked: true, online: false });
    await renderPage();
    expect(screen.getByRole("button", { name: "Download again" })).toBeDisabled();
    // The offline shell has its own navigation.
    expect(screen.queryByRole("navigation", { name: "Offline pages" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Lock this device" }));
    expect(mockLockOffline).toHaveBeenCalled();
    expect(mockLockDevice).not.toHaveBeenCalled();
  });

  it("locks the device while signed in", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Lock this device" }));
    expect(mockLockDevice).toHaveBeenCalled();
  });

  it("syncs now and reports it", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true, outbox: [entry({}), SCORES("pending")] });
    mockSync.mockResolvedValue({ sent: 2, needAttention: 0, stopped: null });
    await renderPage();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Sync now" }));
    });
    expect(mockSync).toHaveBeenCalledWith("u1");
    expect(mockToast).toHaveBeenCalledWith("2 change(s) sent.", "success");
  });

  it("has nothing to sync with an empty queue", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true });
    await renderPage();
    expect(screen.getByRole("button", { name: "Sync now" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Sync now" })).toHaveAttribute("title", "Nothing waiting to sync");
  });

  it("removes its own data after saying how many unsent changes are lost", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true, outbox: [entry({}), SCORES("locked")] });
    mockReadEntry.mockResolvedValue({ summary: {}, change: { problem: "Scores are locked." } });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Remove this device's data" }));
    expect(
      screen.getByText(/2 changes you haven't sent yet are deleted with it and will be lost\./),
    ).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Remove data" }));
    });
    expect(mockWipeDevice).toHaveBeenCalled();
  });

  it("shows the sync log newest first", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true });
    mockReadLog.mockResolvedValue([
      {
        at: "2026-12-14T16:00:00Z",
        kind: "register",
        title: "Primary 3A",
        date: "2026-12-14",
        text: "Register sent.",
        details: ["Absence emails sent to 2 guardian address(es)."],
      },
      { at: "2026-12-13T10:00:00Z", kind: "scores", title: "Mathematics · Primary 3A", text: "4 score(s) sent for Term 1.", details: [] },
    ]);
    await renderPage();
    const log = await screen.findByRole("list", { name: "Sync log, newest first" });
    const items = within(log).getAllByRole("listitem").filter((li) => li.parentElement === log);
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("T[2026-12-14T16:00:00Z]");
    expect(items[0]).toHaveTextContent("D[2026-12-14]");
    expect(items[0]).toHaveTextContent("Register sent.");
    expect(items[0]).toHaveTextContent("Absence emails sent to 2 guardian address(es).");
    expect(items[1]).toHaveTextContent("4 score(s) sent for Term 1.");
  });
});

// ── The queue ─────────────────────────────────────────────────────────────────

describe("the queue", () => {
  const queue = () => screen.getByRole("region", { name: /Changes not sent yet/ });

  it("lists each change with its state, marking those that need attention", async () => {
    mockSnapshot = snapshot({
      profile: profile(),
      unlocked: true,
      outbox: [entry({}), SCORES("conflict"), SCORES("waiting_network")],
    });
    await renderPage();
    const table = within(queue());
    expect(table.getByText("Changes not sent yet (3)")).toBeInTheDocument();
    const rows = table.getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("Primary 3A · D[2026-12-10]");
    expect(rows[0]).toHaveTextContent("Waiting to sync");
    expect(rows[0]).toHaveTextContent("T[2026-12-10T08:05:00Z]");
    expect(rows[1]).toHaveTextContent("Mathematics · Primary 3A · Term 1");
    expect(rows[1]).toHaveTextContent("Changed by someone else (needs your attention)");
    expect(rows[2]).toHaveTextContent("Waiting for the school network");
    expect(rows[2]).toHaveTextContent(/sent when this device is next connected there/);
    expect(rows[2]).not.toHaveTextContent("needs your attention");
  });

  it("opens registers and score sheets on their own pages", async () => {
    mockSnapshot = snapshot({
      profile: profile(),
      unlocked: true,
      outbox: [entry({ state: "roster_changed" }), SCORES("conflict")],
    });
    await renderPage();
    expect(screen.getByRole("link", { name: "Open register Primary 3A · D[2026-12-10]" })).toHaveAttribute(
      "href",
      "/offline/registers/take?class=c1&date=2026-12-10",
    );
    expect(screen.getByRole("link", { name: "Open scores Mathematics · Primary 3A · Term 1" })).toHaveAttribute(
      "href",
      "/offline/scores/sheet?cs=cs1&term=t1",
    );
  });

  it("shows the reason for a refused or locked change", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true, outbox: [entry({ state: "refused" }), SCORES("locked")] });
    mockReadEntry.mockImplementation(async (id: string) => ({
      summary: {},
      change: { problem: id.startsWith("register") ? "You can't take registers for this class." : "Term 1 reports are published." },
    }));
    await renderPage();
    expect(await screen.findByText("You can't take registers for this class.")).toBeInTheDocument();
    expect(screen.getByText("Term 1 reports are published.")).toBeInTheDocument();
  });

  it("exports a locked score sheet to Excel with names from the downloaded sheet", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true, outbox: [SCORES("locked")] });
    const change = {
      classSubjectId: "cs1",
      termId: "t1",
      subject: "Mathematics",
      className: "Primary 3A",
      termName: "Term 1",
      recordedAt: "2026-12-11T09:00:00Z",
      problem: "Scores are locked.",
      cells: {
        "a2:st1": { assessment_id: "a2", student_id: "st1", status: "scored", score: 71, remark: "Good", base: null },
        "a1:st2": { assessment_id: "a1", student_id: "st2", status: "absent", score: null, remark: null, base: null },
        "a9:st7": { assessment_id: "a9", student_id: "st7", status: "scored", score: 5, remark: null, base: null },
      },
    };
    mockReadEntry.mockResolvedValue({ summary: {}, change });
    mockReadBundle.mockResolvedValue({ sheets: [EXAMS_SHEET] });
    await renderPage();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Export scores Mathematics · Primary 3A · Term 1" }));
    });
    expect(mockReadBundle).toHaveBeenCalledWith("exams");
    expect(mockSheetRows).toHaveBeenCalledWith([
      ["Student", "Student number", "Assessment", "Status", "Score", "Remark"],
      ["Abena Owusu", "STU00002", "Class test 1", "Absent", "", ""],
      ["Kwame Asante", "STU00001", "End of term exam", "Scored", 71, "Good"],
      ["st7", "", "a9", "Scored", 5, ""],
    ]);
    expect(mockWriteFile).toHaveBeenCalledWith(expect.anything(), "unsent-scores-mathematics-primary-3a-term-1.xlsx");
  });

  it("offers Export only for locked score sheets", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true, outbox: [entry({ state: "refused" }), SCORES("conflict")] });
    mockReadEntry.mockResolvedValue({ summary: {}, change: {} });
    await renderPage();
    expect(screen.queryByRole("button", { name: /^Export/ })).not.toBeInTheDocument();
  });

  it("discards a change only after confirming", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true, outbox: [entry({}), SCORES("locked")] });
    mockReadEntry.mockResolvedValue({ summary: {}, change: { problem: "Locked." } });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Discard scores Mathematics · Primary 3A · Term 1" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/will not be sent.*Export it first if you want a copy\./)).toBeInTheDocument();
    expect(mockDiscard).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Discard" }));
    });
    expect(mockDiscard).toHaveBeenCalledWith("scores:cs1:t1:locked");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows a failed discard inside the dialog", async () => {
    mockSnapshot = snapshot({ profile: profile(), unlocked: true, outbox: [entry({})] });
    mockDiscard.mockRejectedValue(new Error("The device's storage is full."));
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Discard register Primary 3A · D[2026-12-10]" }));
    await act(async () => {
      fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Discard" }));
    });
    expect(within(screen.getByRole("dialog")).getByText("The device's storage is full.")).toBeInTheDocument();
  });

  it("sorts by a heading click", async () => {
    mockSnapshot = snapshot({
      profile: profile(),
      unlocked: true,
      outbox: [entry({ className: "Primary 5B", id: "r5" }), entry({ className: "Primary 1A", id: "r1" })],
    });
    await renderPage();
    const firstRow = () => within(queue()).getAllByRole("row")[1];
    expect(firstRow()).toHaveTextContent("Primary 5B");
    fireEvent.click(within(queue()).getByRole("button", { name: /^What/ }));
    expect(firstRow()).toHaveTextContent("Primary 1A");
    fireEvent.click(within(queue()).getByRole("button", { name: /^What/ }));
    expect(firstRow()).toHaveTextContent("Primary 5B");
  });
});
