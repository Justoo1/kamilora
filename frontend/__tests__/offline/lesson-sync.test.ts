/**
 * @jest-environment node
 *
 * Lesson registers in the queue: kept per class, day and period, sent to
 * `PUT /attendance/lesson-sheet` with the same body as a day's register, and
 * sent back (changed by someone else, class changed, refused) the same way.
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
import { setUpDevice, wipeDevice } from "@/lib/offline/device";
import {
  lessonEntryId,
  listOutbox,
  readEntry,
  registerEntryId,
  resolveRegister,
  saveLessonRegister,
  saveRegister,
} from "@/lib/offline/outbox";
import { readBundle, readLog, saveBundle } from "@/lib/offline/store";
import { keepLessonRegister, syncOutbox } from "@/lib/offline/sync";
import type { AttendanceBundle, LessonChange } from "@/lib/offline/types";

jest.setTimeout(30_000);

const LINES = [{ student_id: "s1", status: "absent" as const, minutes_late: null, reason: null }];
const LESSON = {
  classId: "c",
  className: "Basic 7A",
  date: "2026-01-14",
  periodId: "p2",
  periodName: "Period 2",
  classSubjectId: "cs-fr",
  subject: "French",
  lines: LINES,
  notes: null,
  baseExists: false,
  baseUpdatedAt: null,
};

function serverSheet(overrides: Record<string, unknown> = {}) {
  return {
    id: "lr1",
    exists: true,
    class_id: "c",
    class_name: "Basic 7A",
    date: "2026-01-14",
    period: { id: "p2", name: "Period 2", sequence: 2, start_time: "09:20:00", end_time: "10:00:00" },
    class_subject_id: "cs-fr",
    subject: "French",
    is_elective: true,
    teacher: { id: "tch-efua", name: "Efua Owusu" },
    may_take: true,
    why_not_mine: null,
    notes: null,
    taken_by: { id: "u2", name: "Yaw Boateng" },
    taken_at: "2026-01-14T09:30:00Z",
    updated_at: "2026-01-14T10:00:00Z",
    lines: [
      { student_id: "s1", status: "absent", minutes_late: null, reason: null, in_class: true, recorded: true },
      { student_id: "gone", status: "present", minutes_late: null, reason: null, in_class: false, recorded: true },
    ],
    notices_sent: 0,
    dropped: [],
    ...overrides,
  };
}

function attendanceBundle(overrides: Partial<AttendanceBundle> = {}): AttendanceBundle {
  return {
    generated_at: "2026-01-15T08:00:00Z",
    today: "2026-01-15",
    days_back: 14,
    days_ahead: 14,
    can_create: true,
    can_update: true,
    class_ids: ["c"],
    registers: [],
    mode: "lesson",
    any_lesson: false,
    teacher_ids: ["tch-efua"],
    lesson_registers: [],
    ...overrides,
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

it("keeps one entry per class, day and period beside the day's register", async () => {
  await saveRegister({ ...LESSON, classId: "c" });
  await saveLessonRegister(LESSON, new Date("2026-01-14T09:05:00Z"));
  await saveLessonRegister({ ...LESSON, periodId: "p3", periodName: "Period 3", subject: "Mathematics" });
  // A correction to the same lesson replaces its marks and keeps when it was first taken.
  await saveLessonRegister(
    { ...LESSON, lines: [{ ...LINES[0], status: "late", minutes_late: 5 }], baseExists: true, baseUpdatedAt: "x" },
    new Date("2026-01-14T09:20:00Z"),
  );

  const ids = (await listOutbox()).map((e) => e.id).sort();
  expect(ids).toEqual(
    [registerEntryId("c", "2026-01-14"), lessonEntryId("c", "2026-01-14", "p2"), lessonEntryId("c", "2026-01-14", "p3")].sort(),
  );
  expect(lessonEntryId("c", "2026-01-14", "p2")).toBe("lesson:c:2026-01-14:p2");
  const entry = await readEntry<LessonChange>(lessonEntryId("c", "2026-01-14", "p2"));
  expect(entry?.summary).toMatchObject({
    kind: "lesson",
    state: "pending",
    classId: "c",
    date: "2026-01-14",
    periodId: "p2",
    periodName: "Period 2",
    subject: "French",
    classSubjectId: "cs-fr",
  });
  expect(entry?.change).toMatchObject({
    lines: [{ student_id: "s1", status: "late", minutes_late: 5 }],
    baseExists: false,
    baseUpdatedAt: null,
    recordedAt: "2026-01-14T09:05:00.000Z",
  });
});

it("sends a lesson register with its base and offline time, then keeps the server's copy", async () => {
  await saveBundle("attendance", attendanceBundle());
  await saveLessonRegister(LESSON, new Date("2026-01-14T09:05:00Z"));
  put.mockResolvedValue(serverSheet({ dropped: ["Yaw Mensah"], notices_sent: 1 }));

  expect(await syncOutbox("u1")).toEqual({ sent: 1, needAttention: 0, stopped: null });
  expect(put).toHaveBeenCalledWith("/attendance/lesson-sheet?class_id=c&period_id=p2&date=2026-01-14", {
    lines: LINES,
    notes: null,
    base_exists: false,
    base_updated_at: null,
    recorded_at: "2026-01-14T09:05:00.000Z",
  });
  expect(await listOutbox()).toEqual([]);
  expect((await readBundle("attendance"))!.lesson_registers).toEqual([
    {
      id: "lr1",
      class_id: "c",
      date: "2026-01-14",
      period_id: "p2",
      class_subject_id: "cs-fr",
      subject: "French",
      teacher_id: "tch-efua",
      teacher: "Efua Owusu",
      is_elective: true,
      updated_at: "2026-01-14T10:00:00Z",
      notes: null,
      taken_by: "Yaw Boateng",
      taken_at: "2026-01-14T09:30:00Z",
      // Only the students still on the register.
      lines: LINES,
    },
  ]);
  // Not in "by lesson" mode: the day register is left alone.
  expect(get).not.toHaveBeenCalled();
  const [log] = await readLog();
  expect(log).toMatchObject({
    kind: "lesson",
    title: "Basic 7A · French, Period 2",
    date: "2026-01-14",
    text: "Lesson register sent.",
    details: [
      "Left out (no longer on this lesson's register): Yaw Mensah.",
      "Emails sent to 1 guardian address(es).",
    ],
  });
});

it("by lesson, fetches the day register the server worked out from the lessons", async () => {
  const stale = {
    id: "d0",
    class_id: "c",
    date: "2026-01-14",
    updated_at: "2026-01-14T08:00:00Z",
    notes: null,
    taken_by: "Yaw Boateng",
    taken_at: "2026-01-14T08:00:00Z",
    lines: [{ student_id: "s1", status: "present" as const, minutes_late: null, reason: null }],
  };
  await saveBundle("attendance", attendanceBundle({ registers: [stale] }));
  await saveLessonRegister(LESSON, new Date("2026-01-14T09:05:00Z"));
  put.mockResolvedValue(serverSheet({ mode: "lesson" }));
  get.mockResolvedValue({
    id: "d0",
    exists: true,
    class_id: "c",
    date: "2026-01-14",
    updated_at: "2026-01-14T10:00:01Z",
    notes: null,
    taken_by: { id: "u2", name: "Yaw Boateng" },
    taken_at: "2026-01-14T08:00:00Z",
    lines: [
      { student_id: "s1", status: "absent", minutes_late: null, reason: null, in_class: true, recorded: true },
    ],
  });

  expect(await syncOutbox("u1")).toEqual({ sent: 1, needAttention: 0, stopped: null });
  expect(get).toHaveBeenCalledWith("/attendance/sheet?class_id=c&date=2026-01-14");
  const day = (await readBundle("attendance"))!.registers;
  expect(day).toHaveLength(1);
  expect(day[0]).toMatchObject({ id: "d0", updated_at: "2026-01-14T10:00:01Z" });
  expect(day[0].lines).toEqual([{ student_id: "s1", status: "absent", minutes_late: null, reason: null }]);
});

it("by lesson, drops the day register when the server no longer has one, and shrugs off a failed fetch", async () => {
  const stale = {
    id: "d0",
    class_id: "c",
    date: "2026-01-14",
    updated_at: "2026-01-14T08:00:00Z",
    notes: null,
    taken_by: null,
    taken_at: null,
    lines: [],
  };
  await saveBundle("attendance", attendanceBundle({ registers: [stale] }));
  await saveLessonRegister(LESSON);
  put.mockResolvedValue(serverSheet({ mode: "lesson" }));
  get.mockResolvedValueOnce({ id: null, exists: false, class_id: "c", date: "2026-01-14", lines: [] });
  expect(await syncOutbox("u1")).toEqual({ sent: 1, needAttention: 0, stopped: null });
  expect((await readBundle("attendance"))!.registers).toEqual([]);

  await saveLessonRegister(LESSON);
  get.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  expect(await syncOutbox("u1")).toEqual({ sent: 1, needAttention: 0, stopped: null });
  expect(await listOutbox()).toEqual([]);
});

it("keeps a lesson register somebody else saved first, with their copy, until settled", async () => {
  await saveLessonRegister(LESSON);
  put.mockRejectedValue(
    new ApiError("Yaw Boateng has already taken the register for Basic 7A, French, Period 2.", 409, "register_changed", {
      sheet: serverSheet(),
    }),
  );
  expect(await syncOutbox("u1")).toEqual({ sent: 0, needAttention: 1, stopped: null });
  const id = lessonEntryId("c", "2026-01-14", "p2");
  const entry = await readEntry<LessonChange>(id);
  expect(entry?.summary.state).toBe("conflict");
  expect(entry?.change.server?.updated_at).toBe("2026-01-14T10:00:00Z");
  expect(entry?.change.problem).toContain("has already taken the register");

  put.mockClear();
  await syncOutbox("u1");
  expect(put).not.toHaveBeenCalled();

  // Settled: sent again against the server's copy.
  await resolveRegister(id, LINES, "Kept mine");
  const settled = await readEntry<LessonChange>(id);
  expect(settled?.summary.state).toBe("pending");
  expect(settled?.change).toMatchObject({
    baseExists: true,
    baseUpdatedAt: "2026-01-14T10:00:00Z",
    notes: "Kept mine",
    periodId: "p2",
  });
  expect(settled?.change.server).toBeUndefined();
  put.mockResolvedValue(serverSheet());
  expect((await syncOutbox("u1")).sent).toBe(1);
  expect(put.mock.calls[0][1]).toMatchObject({ base_exists: true, base_updated_at: "2026-01-14T10:00:00Z" });
});

it("a changed elective list comes back with who is missing", async () => {
  await saveLessonRegister(LESSON);
  put.mockRejectedValue(
    new ApiError("Basic 7A has changed.", 409, "roster_changed", {
      missing: [{ student_id: "s9", full_name: "Abena Darko" }],
      dropped: ["Kofi Mensah"],
      sheet: serverSheet({ exists: false }),
    }),
  );
  await syncOutbox("u1");
  const entry = await readEntry<LessonChange>(lessonEntryId("c", "2026-01-14", "p2"));
  expect(entry?.summary.state).toBe("roster_changed");
  expect(entry?.change.missing).toEqual([{ student_id: "s9", full_name: "Abena Darko" }]);
  expect(entry?.change.dropped).toEqual(["Kofi Mensah"]);
});

it.each([
  [409, null, "This school takes the register once a day."],
  [403, null, "You can only take the register of the lessons you teach."],
  [404, null, "Basic 7A has no lesson in Period 2 on Wednesday 14 Jan 2026."],
])("a refusal (%s) is kept with the server's reason", async (status, code, message) => {
  await saveLessonRegister(LESSON);
  put.mockRejectedValue(new ApiError(message, status, code));
  expect(await syncOutbox("u1")).toEqual({ sent: 0, needAttention: 1, stopped: null });
  const entry = await readEntry<LessonChange>(lessonEntryId("c", "2026-01-14", "p2"));
  expect(entry?.summary.state).toBe("refused");
  expect(entry?.change.problem).toBe(message);
});

it("stops at no connection, and waits for the school network, like a day's register", async () => {
  await saveLessonRegister(LESSON);
  put.mockRejectedValue(new ApiError("You're not connected.", 0, "offline"));
  expect((await syncOutbox("u1")).stopped).toBe("offline");
  expect((await listOutbox())[0].state).toBe("pending");
  put.mockRejectedValue(new ApiError("Only from the office.", 403, "office_network_only"));
  expect(await syncOutbox("u1")).toEqual({ sent: 0, needAttention: 0, stopped: null });
  expect((await listOutbox())[0].state).toBe("waiting_network");
});

it("keeps the server's copy in a download from before lesson registers", async () => {
  const old = attendanceBundle();
  delete old.lesson_registers;
  await saveBundle("attendance", old);
  await keepLessonRegister(serverSheet() as never);
  expect((await readBundle("attendance"))!.lesson_registers?.map((r) => r.id)).toEqual(["lr1"]);
  // Not kept when there is none on the server.
  await keepLessonRegister(serverSheet({ exists: false, id: null, period: { id: "p3" } }) as never);
  expect((await readBundle("attendance"))!.lesson_registers).toHaveLength(1);
});
