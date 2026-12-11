"use client";

// Prevent static prerendering — the global error boundary must be rendered
// dynamically since its content depends on runtime error state.
export const dynamic = "force-dynamic";

/**
 * Global error boundary — replaces the root layout when an unrecoverable
 * error is thrown during rendering.  Must include its own <html>/<body> tags.
 *
 * This file also prevents a Next.js 16 / Turbopack prerender failure that
 * occurs when the framework tries to statically export the default internal
 * _global-error component.
 */
export default function GlobalError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="en">
      <body
        style={{
          display: "flex",
          minHeight: "100vh",
          alignItems: "center",
          justifyContent: "center",
          fontFamily: "sans-serif",
          background: "#0a0a0a",
          color: "#ededed",
        }}
      >
        <div style={{ textAlign: "center", maxWidth: 480 }}>
          <h2 style={{ fontSize: "1.25rem", fontWeight: 600, marginBottom: 8 }}>
            Something went wrong
          </h2>
          <p style={{ fontSize: "0.875rem", color: "#888", marginBottom: 24 }}>
            An unexpected error occurred. Please try again.
          </p>
          <button
            onClick={reset}
            style={{
              padding: "8px 20px",
              borderRadius: 6,
              border: "1px solid #333",
              background: "transparent",
              color: "#ededed",
              cursor: "pointer",
              fontSize: "0.875rem",
            }}
          >
            Try again
          </button>
        </div>
      </body>
    </html>
  );
}
