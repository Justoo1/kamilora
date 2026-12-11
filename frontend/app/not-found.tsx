// Prevent static prerendering — workaround for Next.js 16 Turbopack prerender
// bug where useContext is null in the worker when client components are present.
export const dynamic = "force-dynamic";

export default function NotFound() {
  return (
    <div
      style={{
        display: "flex",
        minHeight: "100vh",
        alignItems: "center",
        justifyContent: "center",
        fontFamily: "sans-serif",
      }}
    >
      <div style={{ textAlign: "center" }}>
        <h2 style={{ fontSize: "1.25rem", fontWeight: 600, marginBottom: 8 }}>
          404 — Page not found
        </h2>
        <p style={{ fontSize: "0.875rem", color: "#888" }}>
          The page you are looking for does not exist.
        </p>
      </div>
    </div>
  );
}
