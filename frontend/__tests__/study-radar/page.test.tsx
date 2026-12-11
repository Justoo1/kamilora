import nextConfig from "@/next.config";

// /study-radar is redirected by next.config.ts rather than a redirect() page:
// a server component that redirects while rendering tripped React 19's dev
// timing ("'StudyRadarPage' cannot have a negative time stamp").
describe("/study-radar (root redirect)", () => {
  it("redirects to /study-radar/studies", async () => {
    const rules = (await nextConfig.redirects?.()) ?? [];
    expect(rules).toContainEqual({
      source: "/study-radar",
      destination: "/study-radar/studies",
      permanent: false,
    });
  });
});
