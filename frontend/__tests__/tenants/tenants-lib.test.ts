import { isRouteOpenWhenOff, priceText, usageText, formatPrice } from "@/lib/tenants";
import { planProblems } from "@/components/tenants/PlanForm";

const PLAN = {
  base_price: "500.00",
  per_student_price: "10.00",
  period_months: 12,
  currency: "GHS",
  is_free: false,
};

describe("tenants helpers", () => {
  it("says what a plan costs", () => {
    expect(priceText(PLAN)).toBe("GHS 500.00 + GHS 10.00 a student, yearly");
    expect(priceText({ ...PLAN, base_price: "0.00", period_months: 4 })).toBe(
      "GHS 10.00 a student, every 4 months (a term)",
    );
    expect(priceText({ ...PLAN, is_free: true })).toBe("Free");
    expect(formatPrice("1200", "USD")).toBe("USD 1,200.00");
  });

  it("shows use against a limit", () => {
    expect(usageText(12, 300)).toBe("12 of 300");
    expect(usageText(12, null)).toBe("12");
  });

  it("keeps only the subscription page open to a switched-off school", () => {
    expect(isRouteOpenWhenOff("/settings/subscription")).toBe(true);
    expect(isRouteOpenWhenOff("/apps")).toBe(true);
    expect(isRouteOpenWhenOff("/school/students")).toBe(false);
    expect(isRouteOpenWhenOff("/settings/users")).toBe(false);
  });
});

describe("plan form rules", () => {
  const form = {
    code: "BASIC",
    name: "Basic",
    description: "",
    active: true,
    public: false,
    sort: "0",
    period_months: 12,
    trial_days: "30",
    base_price: "100.00",
    per_student_price: "0",
    max_students: "",
    max_staff: "",
    max_storage_mb: "",
    apps: null,
  };

  it("accepts a good plan and empty limits", () => {
    expect(planProblems(form)).toEqual({});
  });

  it("lists every problem at once", () => {
    const errors = planProblems({
      ...form,
      code: "no spaces",
      name: "  ",
      trial_days: "400",
      base_price: "-1",
      per_student_price: "1.234",
      max_students: "2.5",
      max_staff: "-3",
    });
    expect(errors).toEqual({
      code: "Code can only have letters, digits, _ and -.",
      name: "Name is required.",
      trial_days: "Trial days must be 365 or less.",
      base_price: "Base price can't be negative.",
      per_student_price: "Price a student must be an amount with at most 2 decimals.",
      max_students: "Most students must be a whole number.",
      max_staff: "Most staff accounts can't be negative.",
    });
  });
});
