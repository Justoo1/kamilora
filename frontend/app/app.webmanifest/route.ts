import { PRODUCT_NAME } from "@/lib/product";

// The installable app. Linked from the dashboard layout only, so a school's
// public website never offers to install the app.
export function GET() {
  return Response.json(
    {
      name: PRODUCT_NAME,
      short_name: PRODUCT_NAME,
      description: `${PRODUCT_NAME}: take registers and enter scores, with or without a connection.`,
      start_url: "/offline",
      scope: "/",
      display: "standalone",
      background_color: "#ffffff",
      theme_color: "#1e293b",
      icons: [
        { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
        { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
        { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
      ],
    },
    { headers: { "Content-Type": "application/manifest+json", "Cache-Control": "public, max-age=3600" } },
  );
}
