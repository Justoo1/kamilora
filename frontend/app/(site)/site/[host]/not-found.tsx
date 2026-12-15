/** A path of a site with nothing at it: drawn inside the site's own header and footer. */
export default function SiteNotFound() {
  return (
    <section className="ws-section" data-bg="none" data-width="narrow" data-spacing="large" style={{ textAlign: "center" }}>
      <div className="ws-inner">
        <h1 className="ws-h1">Page not found</h1>
        <p className="ws-lead" style={{ marginTop: "1rem" }}>
          There is nothing at this address. It may have moved, or the link may be wrong.
        </p>
        <div className="ws-btn-row" style={{ justifyContent: "center" }}>
          {/* A plain link: "/" here is the site's home, which the proxy maps; next/link would go to the app's. */}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a href="/" className="ws-btn">
            Go to the home page
          </a>
        </div>
      </div>
    </section>
  );
}
