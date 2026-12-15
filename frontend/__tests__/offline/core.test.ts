/**
 * @jest-environment node
 */
import "fake-indexeddb/auto";

import { seal, unseal } from "@/lib/offline/crypto";
import { idbAll, idbGet } from "@/lib/offline/db";
import {
  MAX_PIN_TRIES,
  pinProblem,
  readProfile,
  setUpDevice,
  signOutDevice,
  unlockWithPin,
  updateProfile,
  wipeDevice,
} from "@/lib/offline/device";
import {
  cellKey,
  discardEntry,
  listOutbox,
  readEntry,
  registerEntryId,
  resolveRegister,
  resolveScores,
  saveRegister,
  saveScoreCells,
  scoresEntryId,
} from "@/lib/offline/outbox";
import { isUnlocked, lockDevice } from "@/lib/offline/session";
import { readBundle, saveBundle } from "@/lib/offline/store";
import type { RegisterChange, SchoolBundle, ScoresChange } from "@/lib/offline/types";

// PBKDF2 at full strength takes ~0.3 s a derivation; fine, but keep the
// number of set-ups per test small.
jest.setTimeout(30_000);

const USER = { userId: "u1", userName: "Efua Owusu", companyId: "c1" };
const PIN = "kente-2026";

async function setUp(pin = PIN) {
  return setUpDevice({ ...USER, pin, scope: "mine", maxDays: 14 });
}

function school(): SchoolBundle {
  return {
    generated_at: "2026-01-15T08:00:00Z",
    today: "2026-01-15",
    time_zone: "Africa/Accra",
    scope: "mine",
    year: { id: "y", name: "2025/26", start_date: "2025-09-01", end_date: "2026-07-31" },
    terms: [],
    school_days: [0, 1, 2, 3, 4],
    closures: [],
    periods: [],
    classes: [],
    enrollments: [],
    students: [
      {
        id: "s1",
        student_number: "STU00001",
        first_name: "Kofi",
        last_name: "Mensah",
        full_name: "Kofi Mensah",
        gender: null,
        date_of_birth: null,
        status: "active",
        phone: null,
        email: null,
        address: null,
        medical_notes: "Asthma",
        guardians: [],
      },
    ],
    timetable: [],
  };
}

beforeEach(async () => {
  await wipeDevice();
});

describe("PIN rules", () => {
  it.each([
    ["", "PIN is required."],
    ["12345", "PIN must be at least 6 characters."],
    ["111111", "PIN can't be one character repeated."],
    ["123456", "PIN can't be a run of digits like 123456."],
    ["987654", "PIN can't be a run of digits like 123456."],
  ])("refuses %p", (pin, message) => {
    expect(pinProblem(pin)).toBe(message);
  });

  it("accepts a passphrase or an irregular number", () => {
    expect(pinProblem(PIN)).toBeNull();
    expect(pinProblem("480215")).toBeNull();
  });
});

describe("encryption", () => {
  it("round-trips and refuses the wrong key", async () => {
    const a = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, [
      "encrypt",
      "decrypt",
    ]);
    const b = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, [
      "encrypt",
      "decrypt",
    ]);
    const sealed = await seal(a, { name: "Ama Owusu" });
    expect(sealed.ct).not.toContain("Ama");
    expect(await unseal(a, sealed)).toEqual({ name: "Ama Owusu" });
    await expect(unseal(b, sealed)).rejects.toBeDefined();
  });
});

describe("device profile", () => {
  it("sets up, keeps data encrypted and unlocks with the PIN only", async () => {
    await setUp();
    expect(isUnlocked()).toBe(true);
    await saveBundle("school", school());
    const stored = await idbGet<{ ct: string }>("data", "school");
    expect(JSON.stringify(stored)).not.toContain("Asthma");

    lockDevice();
    await expect(readBundle("school")).rejects.toThrow("Enter this device's PIN");
    const wrong = await unlockWithPin("not-the-pin");
    expect(wrong).toEqual({ ok: false, reason: "wrong", triesLeft: MAX_PIN_TRIES - 1 });
    expect((await readProfile())?.failedTries).toBe(1);

    const right = await unlockWithPin(PIN);
    expect(right.ok).toBe(true);
    expect((await readProfile())?.failedTries).toBe(0);
    expect((await readBundle("school"))?.students[0].medical_notes).toBe("Asthma");
  });

  it("wipes everything after ten wrong tries in a row", async () => {
    await setUp();
    await saveBundle("school", school());
    lockDevice();
    await updateProfile({ failedTries: MAX_PIN_TRIES - 1 });
    expect(await unlockWithPin("wrong-again")).toEqual({ ok: false, reason: "wiped" });
    expect(await readProfile()).toBeNull();
    expect(await idbGet("data", "school")).toBeUndefined();
  });

  it("deletes the downloads, not the queue, after too long without a sync", async () => {
    await setUp();
    await saveBundle("school", school());
    await saveRegister({
      classId: "c",
      className: "Primary 3A",
      date: "2026-01-14",
      lines: [],
      notes: null,
      baseExists: false,
      baseUpdatedAt: null,
    });
    await updateProfile({ lastSyncAt: "2026-01-01T08:00:00Z", downloadedAt: "2026-01-01T08:00:00Z" });
    lockDevice();
    const result = await unlockWithPin(PIN, Date.parse("2026-01-20T08:00:00Z"));
    expect(result.ok && result.expired).toBe(true);
    expect(await idbGet("data", "school")).toBeUndefined();
    expect((await listOutbox()).map((e) => e.id)).toEqual([registerEntryId("c", "2026-01-14")]);
  });

  it("signing out keeps unsent changes and drops the rest", async () => {
    await setUp();
    await saveBundle("school", school());
    await saveRegister({
      classId: "c",
      className: "Primary 3A",
      date: "2026-01-14",
      lines: [],
      notes: null,
      baseExists: false,
      baseUpdatedAt: null,
    });
    await signOutDevice();
    expect(isUnlocked()).toBe(false);
    expect(await readProfile()).not.toBeNull();
    expect(await idbGet("data", "school")).toBeUndefined();
    expect(await idbAll("outbox")).toHaveLength(1);

    await unlockWithPin(PIN);
    await discardEntry(registerEntryId("c", "2026-01-14"));
    await signOutDevice();
    expect(await readProfile()).toBeNull();
  });

  it("a new set-up starts from nothing", async () => {
    await setUp();
    await saveBundle("school", school());
    await setUp("another-pin");
    expect(await idbGet("data", "school")).toBeUndefined();
  });
});

describe("the queue", () => {
  beforeEach(async () => {
    await setUp();
  });

  it("a register keeps its base and first time across edits", async () => {
    const base = {
      classId: "c",
      className: "Primary 3A",
      date: "2026-01-14",
      notes: null,
      baseExists: true,
      baseUpdatedAt: "2026-01-14T07:00:00Z",
    };
    await saveRegister(
      { ...base, lines: [{ student_id: "s1", status: "absent", minutes_late: null, reason: null }] },
      new Date("2026-01-14T08:00:00Z"),
    );
    await saveRegister(
      {
        ...base,
        baseUpdatedAt: "2026-01-14T09:30:00Z",
        lines: [{ student_id: "s1", status: "late", minutes_late: 5, reason: null }],
      },
      new Date("2026-01-14T09:00:00Z"),
    );
    const entry = await readEntry<RegisterChange>(registerEntryId("c", "2026-01-14"));
    expect(entry?.summary).toMatchObject({ state: "pending", userId: "u1", className: "Primary 3A" });
    expect(entry?.change.lines[0].status).toBe("late");
    expect(entry?.change.baseUpdatedAt).toBe("2026-01-14T07:00:00Z");
    expect(entry?.change.recordedAt).toBe("2026-01-14T08:00:00.000Z");
    const record = await idbGet<{ payload: { ct: string } }>("outbox", entry!.summary.id);
    expect(JSON.stringify(record?.payload)).not.toContain("late");
  });

  it("resolving a register sends against the server's copy", async () => {
    const id = registerEntryId("c", "2026-01-14");
    await saveRegister({
      classId: "c",
      className: "Primary 3A",
      date: "2026-01-14",
      lines: [],
      notes: null,
      baseExists: false,
      baseUpdatedAt: null,
    });
    const { markEntry } = await import("@/lib/offline/outbox");
    await markEntry(id, "conflict", {
      server: { exists: true, updated_at: "2026-01-14T10:00:00Z" } as RegisterChange["server"],
      problem: "Changed.",
    });
    expect((await listOutbox())[0].state).toBe("conflict");
    await resolveRegister(id, [{ student_id: "s1", status: "present", minutes_late: null, reason: null }], "Rain");
    const entry = await readEntry<RegisterChange>(id);
    expect(entry?.summary.state).toBe("pending");
    expect(entry?.change).toMatchObject({
      baseExists: true,
      baseUpdatedAt: "2026-01-14T10:00:00Z",
      notes: "Rain",
    });
    expect(entry?.change.server).toBeUndefined();
  });

  const SHEET = {
    classSubjectId: "cs",
    termId: "t",
    classId: "c",
    className: "Primary 3A",
    subject: "Mathematics",
    termName: "Term 2",
  };

  it("score cells merge, keep their first base and leave when set back", async () => {
    const id = scoresEntryId("cs", "t");
    const base = { status: "scored" as const, score: 10, remark: null };
    const baseOf = () => base;
    await saveScoreCells(SHEET, [
      { assessment_id: "a", student_id: "s1", status: "scored", score: 12, remark: null },
      { assessment_id: "a", student_id: "s2", status: "absent", score: 99, remark: "Sick" },
    ], baseOf);
    // A later edit of the same cell keeps the base it started from.
    await saveScoreCells(SHEET, [
      { assessment_id: "a", student_id: "s1", status: "scored", score: 14, remark: null },
    ], () => ({ status: "scored", score: 12, remark: null }));
    let entry = await readEntry<ScoresChange>(id);
    expect(entry?.change.cells[cellKey("a", "s1")]).toMatchObject({ score: 14, base });
    expect(entry?.change.cells[cellKey("a", "s2")]).toMatchObject({ status: "absent", score: null });

    await saveScoreCells(SHEET, [
      { assessment_id: "a", student_id: "s1", status: "scored", score: 10, remark: null },
    ], baseOf);
    entry = await readEntry<ScoresChange>(id);
    expect(Object.keys(entry!.change.cells)).toEqual([cellKey("a", "s2")]);

    await saveScoreCells(SHEET, [
      { assessment_id: "a", student_id: "s2", status: "scored", score: 10, remark: null },
    ], baseOf);
    expect(await readEntry(id)).toBeNull();
  });

  it("an edit sends a refused sheet again; a locked or conflicted one keeps its state", async () => {
    const id = scoresEntryId("cs", "t");
    const { markEntry } = await import("@/lib/offline/outbox");
    const cell = (score: number) => [
      { assessment_id: "a", student_id: "s1", status: "scored" as const, score, remark: null },
    ];
    await saveScoreCells(SHEET, cell(60), () => null);
    await markEntry(id, "refused", { problem: "Score can't be above 50." });
    await saveScoreCells(SHEET, cell(45), () => null);
    let entry = await readEntry<ScoresChange>(id);
    expect(entry?.summary.state).toBe("pending");
    expect(entry?.change.problem).toBeUndefined();

    for (const state of ["locked", "conflict", "waiting_network"] as const) {
      await markEntry(id, state, { problem: "Kept." });
      await saveScoreCells(SHEET, cell(44), () => null);
      entry = await readEntry<ScoresChange>(id);
      expect(entry?.summary.state).toBe(state);
      expect(entry?.change.problem).toBe("Kept.");
    }
  });

  it("resolving score conflicts", async () => {
    const id = scoresEntryId("cs", "t");
    await saveScoreCells(SHEET, [
      { assessment_id: "a", student_id: "s1", status: "scored", score: 15, remark: null },
      { assessment_id: "a", student_id: "s2", status: "scored", score: 8, remark: null },
    ], () => null);
    const { replaceChange } = await import("@/lib/offline/outbox");
    const entry = await readEntry<ScoresChange>(id);
    const theirs = { status: "scored" as const, score: 11, remark: null };
    await replaceChange(id, "conflict", {
      ...entry!.change,
      conflicts: [
        { assessment_id: "a", assessment_name: "Test 1", student_id: "s1", student_name: "Kofi", yours: null, theirs },
        { assessment_id: "a", assessment_name: "Test 1", student_id: "s2", student_name: "Ama", yours: null, theirs },
      ],
    });
    await resolveScores(id, { [cellKey("a", "s1")]: "mine" });
    let after = await readEntry<ScoresChange>(id);
    expect(after?.summary.state).toBe("conflict");
    expect(after?.change.cells[cellKey("a", "s1")].base).toEqual(theirs);
    expect(after?.change.conflicts).toHaveLength(1);

    await resolveScores(id, { [cellKey("a", "s2")]: "theirs" });
    after = await readEntry<ScoresChange>(id);
    expect(after?.summary.state).toBe("pending");
    expect(Object.keys(after!.change.cells)).toEqual([cellKey("a", "s1")]);
  });
});
