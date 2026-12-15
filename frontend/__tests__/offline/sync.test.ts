/**
 * @jest-environment node
 */
import "fake-indexeddb/auto";

const get = jest.fn();
const put = jest.fn();
jest.mock("@/lib/api-client", () => {
  class ApiError extends Error {
    constructor(
      message: string,
      public status: number,
      public code: string | null = null,
      public details: unknown = null,
    ) {
      super(message);
    }
  }
  return { ApiError, apiClient: { get: (...a: unknown[]) => get(...a), put: (...a: unknown[]) => put(...a) } };
});

import { ApiError } from "@/lib/api-client";
import { readProfile, setUpDevice, updateProfile, wipeDevice } from "@/lib/offline/device";
import {
  cellKey,
  listOutbox,
  readEntry,
  registerEntryId,
  saveRegister,
  saveScoreCells,
  scoresEntryId,
} from "@/lib/offline/outbox";
import { lockDevice } from "@/lib/offline/session";
import { readBundle, readLog, saveBundle } from "@/lib/offline/store";
import { downloadBundles, reportText, syncOutbox } from "@/lib/offline/sync";
import type { AttendanceBundle, RegisterChange, ScoresChange } from "@/lib/offline/types";

jest.setTimeout(30_000);

const LINES = [{ student_id: "s1", status: "absent" as const, minutes_late: null, reason: null }];
const REGISTER = {
  classId: "c",
  className: "Primary 3A",
  date: "2026-01-14",
  lines: LINES,
  notes: null,
  baseExists: false,
  baseUpdatedAt: null,
};
const SHEET_REF = {
  classSubjectId: "cs",
  termId: "t",
  classId: "c",
  className: "Primary 3A",
  subject: "Mathematics",
  termName: "Term 2",
};

function serverSheet(overrides: Record<string, unknown> = {}) {
  return {
    id: "r1",
    exists: true,
    class_id: "c",
    class_name: "Primary 3A",
    date: "2026-01-14",
    notes: null,
    taken_by: { id: "u1", name: "Efua Owusu" },
    taken_at: "2026-01-14T08:00:00Z",
    updated_at: "2026-01-14T10:00:00Z",
    lines: [
      { student_id: "s1", status: "absent", minutes_late: null, reason: null, in_class: true, recorded: true },
    ],
    notices_sent: 0,
    dropped: [],
    ...overrides,
  };
}

function attendanceBundle(): AttendanceBundle {
  return {
    generated_at: "2026-01-15T08:00:00Z",
    today: "2026-01-15",
    days_back: 14,
    days_ahead: 14,
    can_create: true,
    can_update: true,
    class_ids: ["c"],
    registers: [],
  };
}

beforeEach(async () => {
  get.mockReset();
  put.mockReset();
  await wipeDevice();
  await setUpDevice({
    userId: "u1",
    userName: "Efua Owusu",
    companyId: "co",
    pin: "kente-2026",
    scope: "mine",
    maxDays: 14,
  });
});

it("sends a register with its base and offline time, then keeps the server's copy", async () => {
  await saveBundle("attendance", attendanceBundle());
  await saveRegister(REGISTER, new Date("2026-01-14T08:05:00Z"));
  put.mockResolvedValue(serverSheet({ dropped: ["Yaw Boateng"], notices_sent: 2 }));

  const report = await syncOutbox("u1");
  expect(report).toEqual({ sent: 1, needAttention: 0, stopped: null });
  expect(put).toHaveBeenCalledWith("/attendance/sheet?class_id=c&date=2026-01-14", {
    lines: LINES,
    notes: null,
    base_exists: false,
    base_updated_at: null,
    recorded_at: "2026-01-14T08:05:00.000Z",
  });
  expect(await listOutbox()).toEqual([]);
  const kept = (await readBundle("attendance"))!.registers;
  expect(kept).toEqual([
    expect.objectContaining({ id: "r1", updated_at: "2026-01-14T10:00:00Z", lines: LINES }),
  ]);
  const [log] = await readLog();
  expect(log.text).toBe("Register sent.");
  expect(log.details).toEqual([
    "Left out (no longer in Primary 3A): Yaw Boateng.",
    "Absence emails sent to 2 guardian address(es).",
  ]);
  expect((await readProfile())?.lastSyncAt).not.toBeNull();
});

it("keeps a register somebody else saved first, with their copy", async () => {
  await saveRegister(REGISTER);
  put.mockRejectedValue(
    new ApiError("Efua has already taken the register.", 409, "register_changed", {
      sheet: serverSheet(),
    }),
  );
  const report = await syncOutbox("u1");
  expect(report.needAttention).toBe(1);
  const entry = await readEntry<RegisterChange>(registerEntryId("c", "2026-01-14"));
  expect(entry?.summary.state).toBe("conflict");
  expect(entry?.change.server?.updated_at).toBe("2026-01-14T10:00:00Z");
  expect(entry?.change.problem).toBe("Efua has already taken the register.");
  // Not sent again until the person settles it.
  put.mockClear();
  await syncOutbox("u1");
  expect(put).not.toHaveBeenCalled();
});

it("a changed class list comes back with who is missing", async () => {
  await saveRegister(REGISTER);
  put.mockRejectedValue(
    new ApiError("Primary 3A has changed.", 409, "roster_changed", {
      missing: [{ student_id: "s9", full_name: "Abena Darko" }],
      dropped: [],
      sheet: serverSheet({ exists: false }),
    }),
  );
  await syncOutbox("u1");
  const entry = await readEntry<RegisterChange>(registerEntryId("c", "2026-01-14"));
  expect(entry?.summary.state).toBe("roster_changed");
  expect(entry?.change.missing).toEqual([{ student_id: "s9", full_name: "Abena Darko" }]);
});

it("stops at no connection or a lapsed session and keeps everything", async () => {
  await saveRegister(REGISTER);
  await saveRegister({ ...REGISTER, date: "2026-01-13" });
  put.mockRejectedValue(new ApiError("You're not connected.", 0, "offline"));
  expect(await syncOutbox("u1")).toEqual({ sent: 0, needAttention: 0, stopped: "offline" });
  expect(put).toHaveBeenCalledTimes(1);
  put.mockRejectedValue(new ApiError("Session expired.", 401));
  expect((await syncOutbox("u1")).stopped).toBe("signed_out");
  expect((await listOutbox()).map((e) => e.state)).toEqual(["pending", "pending"]);
});

it("an office-only sign-in waits for the school network", async () => {
  await saveRegister(REGISTER);
  put.mockRejectedValue(new ApiError("Only from the office.", 403, "office_network_only"));
  expect(await syncOutbox("u1")).toEqual({ sent: 0, needAttention: 0, stopped: null });
  expect((await listOutbox())[0].state).toBe("waiting_network");
  // Tried again on the next run.
  put.mockResolvedValue(serverSheet());
  expect((await syncOutbox("u1")).sent).toBe(1);
});

it("only the queue's owner sends it, and only unlocked", async () => {
  await saveRegister(REGISTER);
  expect((await syncOutbox("someone-else")).stopped).toBe("other_user");
  lockDevice();
  expect((await syncOutbox("u1")).stopped).toBe("locked");
  expect(put).not.toHaveBeenCalled();
});

describe("score sheets", () => {
  const theirs = { status: "scored" as const, score: 11, remark: null };

  beforeEach(async () => {
    await saveScoreCells(
      SHEET_REF,
      [
        { assessment_id: "a", student_id: "s1", status: "scored", score: 15, remark: null },
        { assessment_id: "a", student_id: "s2", status: "absent", score: null, remark: null },
      ],
      (_a, student) => (student === "s1" ? { status: "scored", score: 10, remark: null } : null),
      new Date("2026-01-14T10:30:00Z"),
    );
  });

  it("sends each cell with its base; conflicts stay, the rest are done", async () => {
    put.mockResolvedValue({
      class_subject_id: "cs",
      term: { id: "t", name: "Term 2" },
      students: [],
      saved: 1,
      dropped: [],
      conflicts: [
        {
          assessment_id: "a",
          assessment_name: "Test 1",
          student_id: "s1",
          student_name: "Kofi Mensah",
          yours: { status: "scored", score: 15, remark: null },
          theirs,
        },
      ],
    });
    const report = await syncOutbox("u1");
    expect(report).toEqual({ sent: 0, needAttention: 1, stopped: null });
    const [path, body] = put.mock.calls[0];
    expect(path).toBe("/exams/sheet?class_subject_id=cs&term_id=t");
    expect(body.check_base).toBe(true);
    expect(body.recorded_at).toBe("2026-01-14T10:30:00.000Z");
    expect(body.scores).toEqual([
      {
        assessment_id: "a",
        student_id: "s1",
        status: "scored",
        score: 15,
        remark: null,
        base: { status: "scored", score: 10, remark: null },
      },
      { assessment_id: "a", student_id: "s2", status: "absent", score: null, remark: null, base: null },
    ]);
    const entry = await readEntry<ScoresChange>(scoresEntryId("cs", "t"));
    expect(entry?.summary.state).toBe("conflict");
    expect(Object.keys(entry!.change.cells)).toEqual([cellKey("a", "s1")]);
    expect(entry?.change.conflicts?.[0].theirs).toEqual(theirs);
  });

  it("a sheet with no conflicts leaves the queue", async () => {
    put.mockResolvedValue({
      class_subject_id: "cs",
      term: { id: "t", name: "Term 2" },
      students: [],
      saved: 2,
      dropped: ["Yaw Boateng, Test 1 (no longer takes Mathematics in Primary 3A)"],
      conflicts: [],
    });
    expect((await syncOutbox("u1")).sent).toBe(1);
    expect(await listOutbox()).toEqual([]);
    const [log] = await readLog();
    expect(log.text).toBe("2 score(s) sent for Term 2.");
    expect(log.details[0]).toContain("Yaw Boateng");
  });

  it("locked scores are kept to export or discard", async () => {
    put.mockRejectedValue(
      new ApiError("Term reports for Primary 3A are published.", 409, "scores_locked"),
    );
    await syncOutbox("u1");
    expect((await listOutbox())[0].state).toBe("locked");
  });
});

describe("download", () => {
  it("stores the three bundles encrypted and notes the sync", async () => {
    get.mockImplementation((path: string) => {
      if (path === "/company/offline-settings") {
        return Promise.resolve({ offline_allowed: true, offline_max_days: 7 });
      }
      if (path.startsWith("/school/")) {
        return Promise.resolve({ classes: [{}, {}], students: [{}], terms: [] });
      }
      if (path.startsWith("/attendance/")) return Promise.resolve(attendanceBundle());
      return Promise.reject(new ApiError("No access.", 403));
    });
    const result = await downloadBundles("all", new Date("2026-01-15T08:00:00Z"));
    expect(result).toEqual({ skipped: ["exams"], classes: 2, students: 1, sheets: 0 });
    expect(get).toHaveBeenCalledWith("/school/offline/bundle?scope=all");
    const profile = await readProfile();
    expect(profile).toMatchObject({
      scope: "all",
      maxDays: 7,
      lastSyncAt: "2026-01-15T08:00:00.000Z",
    });
    expect(Object.keys(profile!.sizes).sort()).toEqual(["attendance", "school"]);
    expect(await readBundle("exams")).toBeNull();
  });

  it("refuses, and deletes the downloads, when the organisation turned it off", async () => {
    await saveBundle("attendance", attendanceBundle());
    await updateProfile({ sizes: { attendance: 10 } });
    get.mockResolvedValue({ offline_allowed: false, offline_max_days: 14 });
    await expect(downloadBundles("mine")).rejects.toThrow("turned off working offline");
    expect(await readBundle("attendance")).toBeNull();
  });
});

it("report text", () => {
  expect(reportText({ sent: 0, needAttention: 0, stopped: null })).toBeNull();
  expect(reportText({ sent: 2, needAttention: 1, stopped: "offline" })).toBe(
    "2 change(s) sent. 1 need your attention on the Offline page. The connection dropped; the rest will be sent later.",
  );
});
