import { loginPathFor, safeNextPath } from "@/lib/login-redirect";

describe("safeNextPath", () => {
  it("keeps a page on this site, with its query and hash", () => {
    expect(safeNextPath("/sop-tracker/documents/42?tab=versions#rev")).toBe(
      "/sop-tracker/documents/42?tab=versions#rev",
    );
  });

  it.each([
    ["another site", "https://evil.example/apps"],
    ["a protocol-relative URL", "//evil.example/apps"],
    ["a backslash trick", "/\\evil.example"],
    ["a javascript: URL", "javascript:alert(1)"],
    ["a relative path", "apps"],
    ["the site root", "/"],
    ["the login page", "/login?next=/apps"],
    ["the SSO callback", "/sso-callback?access_token=x"],
    ["nothing", null],
  ])("refuses %s", (_label, raw) => {
    expect(safeNextPath(raw)).toBeNull();
  });
});

describe("loginPathFor", () => {
  it("remembers the page in ?next=", () => {
    expect(loginPathFor("/hr/employees?tab=training")).toBe(
      "/login?next=%2Fhr%2Femployees%3Ftab%3Dtraining",
    );
  });

  it("is a plain /login when there is no page worth returning to", () => {
    expect(loginPathFor("/")).toBe("/login");
    expect(loginPathFor("https://evil.example")).toBe("/login");
  });
});
