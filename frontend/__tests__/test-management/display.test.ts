import {
  ageLabel,
  PAIN_CATEGORY_LABELS,
  TRISTATE_LABELS,
  VACCINE_LABELS,
  weightKg,
} from "@/lib/test-management";

/**
 * The display helpers, which is where "blank means absent" is enforced on the
 * frontend. The backend already distinguishes null from zero; these are what
 * stop the UI collapsing the two back together.
 */

describe("weightKg", () => {
  it("converts stored grams to kilograms", () => {
    expect(weightKg("12500")).toBe("12.50");
  });

  it("returns blank for an animal nobody has weighed", () => {
    // Not "0.00" — an animal that has never been on a scale is not an animal
    // that weighs nothing.
    expect(weightKg(null)).toBe("");
  });

  it("keeps a real zero-adjacent weight rather than blanking it", () => {
    // A 20 g mouse is a real animal; only null is blank.
    expect(weightKg("20")).toBe("0.02");
  });
});

describe("ageLabel", () => {
  it("formats years and months", () => {
    expect(ageLabel({ age_years: 5, age_months: 3 })).toBe("5 yrs 3 mths");
  });

  it("returns blank when the birth date is unknown", () => {
    expect(ageLabel({ age_years: null, age_months: null })).toBe("");
  });

  it("does not blank a newborn", () => {
    // 0 yrs 0 mths is a real age. Treating it as falsy would hide it.
    expect(ageLabel({ age_years: 0, age_months: 0 })).toBe("0 yrs 0 mths");
  });
});

describe("label maps", () => {
  it("covers every pain category", () => {
    expect(Object.keys(PAIN_CATEGORY_LABELS).sort()).toEqual(["b", "c", "d", "e"]);
  });

  it("covers every vaccine type", () => {
    expect(Object.keys(VACCINE_LABELS).sort()).toEqual([
      "distemper_parvo",
      "rabies",
    ]);
  });

  it("keeps N/A distinct from No", () => {
    // Two different clinical answers. A boolean would have collapsed them.
    expect(TRISTATE_LABELS.na).toBe("N/A");
    expect(TRISTATE_LABELS.no).toBe("No");
    expect(TRISTATE_LABELS.na).not.toBe(TRISTATE_LABELS.no);
  });
});
