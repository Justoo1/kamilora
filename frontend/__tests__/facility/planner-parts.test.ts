import {
  daysText,
  parseDays,
  parseNumbers,
  sanitizeDesignHtml,
} from "@/app/(dashboard)/facility/components/planner/parts";

describe("study planner: study days", () => {
  it("writes runs of days short and reads them back", () => {
    expect(daysText([1, 2, 3, 4, 8])).toBe("1 to 4, 8");
    expect(parseDays("1 to 4, 8")).toEqual([1, 2, 3, 4, 8]);
    expect(parseDays("-7, -1")).toEqual([-7, -1]);
  });

  it("has no Day 0 and refuses what it can't read", () => {
    expect(parseDays("-1 to 1")).toEqual([-1, 1]);
    expect(parseDays("0")).toBeNull();
    expect(parseDays("Day one")).toBeNull();
    expect(parseDays("5 to 1")).toBeNull();
  });

  it("reads group numbers", () => {
    expect(parseNumbers("1 to 3, 5")).toEqual([1, 2, 3, 5]);
    expect(parseNumbers("x")).toBeNull();
  });
});

describe("study planner: design text sanitiser", () => {
  it("keeps layout and table merges", () => {
    const out = sanitizeDesignHtml('<table><tr><td colspan="2" style="color:red">Group 1</td></tr></table>');
    expect(out).toContain('colspan="2"');
    expect(out).toContain("Group 1");
    expect(out).not.toContain("style");
  });

  it("drops scripts, handlers and links", () => {
    const out = sanitizeDesignHtml(
      '<p onclick="alert(1)">Dose<script>alert(2)</script><img src=x onerror="alert(3)"><a href="javascript:alert(4)">here</a></p>',
    );
    expect(out).toBe("<p>Dosehere</p>");
  });
});
