import type { NextConfig } from "next";

// Content-Security-Policy is set dynamically in proxy.ts with a per-request
// nonce so Next.js App Router RSC payload scripts are covered without
// requiring 'unsafe-inline' on script-src.

const nextConfig: NextConfig = {
  output: "standalone",

  images: {
    remotePatterns: [],
  },

  async headers() {
    return [
      // The offline service worker must be re-checked on every visit, so a
      // new deployment's worker replaces the old one (docs: SERVER_SETUP_GUIDE,
      // "Working offline").
      {
        source: "/sw.js",
        headers: [
          { key: "Cache-Control", value: "no-cache, max-age=0" },
          { key: "Service-Worker-Allowed", value: "/" },
        ],
      },
    ];
  },

  async redirects() {
    return [
      // /hr with no sub-path → default to the employees list
      { source: "/hr", destination: "/hr/employees", permanent: false },
      // /facility with no sub-path → default to the reservations list
      { source: "/facility", destination: "/facility/reservations", permanent: false },
      // /study-radar → the studies list. Here rather than a redirect() page: a
      // server component that redirects while rendering trips React 19's dev
      // timing ("'StudyRadarPage' cannot have a negative time stamp").
      { source: "/study-radar", destination: "/study-radar/studies", permanent: false },
      // NOTE: /sop-tracker is deliberately NOT redirected here. A server-side
      // redirect cannot see the caller's permissions, and sending everyone to
      // /sop-tracker/documents dumped anyone without a document-read verb (a
      // Reading Admin, a SOP Configuration Admin) straight onto Access Denied —
      // which reads as "the whole module is closed to me". The landing page at
      // app/(dashboard)/sop-tracker/page.tsx picks the first surface the user
      // can actually open.
    ];
  },
};

export default nextConfig;
