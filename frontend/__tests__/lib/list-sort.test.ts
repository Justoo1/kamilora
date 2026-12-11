import { ariaSort, nextSort, sortParam, sortRows } from "@/lib/list-sort";
import { clearField, fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { ApiError } from "@/lib/api-client";

describe("column-heading sort", () => {
  it("starts a new column ascending, then flips on each click", () => {
    let state = { sort: "", dir: "asc" as const } as { sort: string; dir: "asc" | "desc" };
    state = nextSort(state, "name");
    expect(state).toEqual({ sort: "name", dir: "asc" });
    state = nextSort(state, "name");
    expect(state).toEqual({ sort: "name", dir: "desc" });
    state = nextSort(state, "name");
    expect(state).toEqual({ sort: "name", dir: "asc" });
    state = nextSort({ sort: "name", dir: "desc" }, "date");
    expect(state).toEqual({ sort: "date", dir: "asc" });
  });

  it("serialises for the API and omits an unchosen sort", () => {
    expect(sortParam("", "desc")).toBeUndefined();
    expect(sortParam("name", "asc")).toBe("name");
    expect(sortParam("name", "desc")).toBe("-name");
    expect(ariaSort("name", { sort: "name", dir: "desc" })).toBe("descending");
    expect(ariaSort("date", { sort: "name", dir: "desc" })).toBe("none");
  });

  it("sorts text case-insensitively with blanks last", () => {
    const rows = [{ t: "beta" }, { t: "" }, { t: "Alpha" }, { t: "item 10" }, { t: "item 9" }];
    const sorted = sortRows(rows, { sort: "t", dir: "asc" }, { t: (r) => r.t }).map((r) => r.t);
    expect(sorted).toEqual(["Alpha", "beta", "item 9", "item 10", ""]);
  });
});

describe("api error mapping", () => {
  const err = new ApiError("End date must be on or after Start date.", 422, "unprocessable_entity", {
    fields: { end_date: "End date must be on or after Start date." },
  });

  it("files messages under their field and keeps the banner empty", () => {
    expect(fieldErrorsFrom(err)).toEqual({ end_date: "End date must be on or after Start date." });
    expect(formErrorFrom(err)).toBeNull();
    expect(clearField(fieldErrorsFrom(err), "end_date")).toEqual({});
  });

  it("never shows a raw 500", () => {
    expect(formErrorFrom(new ApiError("Request failed with status 500", 500))).toBe(
      "Something went wrong on our side. Please try again.",
    );
  });
});
