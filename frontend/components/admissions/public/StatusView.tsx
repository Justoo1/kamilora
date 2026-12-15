/**
 * Where one application stands, as the family sees it on the school's site,
 * and what is shown when the link does not lead to one. No hooks and no
 * browser code: the status page draws these on the server.
 */

import type { PublicStatus } from "@/lib/admissions";
import { siteDate } from "@/lib/website-site";

export function StatusView({ status }: { status: PublicStatus }) {
  return (
    <>
      <div className="ws-page-head">
        <div className="ws-inner" style={{ maxWidth: "44rem", margin: "0 auto" }}>
          <h1 className="ws-h1">Application {status.reference}</h1>
        </div>
      </div>
      <section className="ws-section" data-bg="none" data-width="narrow" data-spacing="normal">
        <div className="ws-inner" style={{ display: "grid", gap: "1.5rem" }}>
          <dl className="ws-contact">
            <div>
              <dt>Child</dt>
              <dd>{status.child_name}</dd>
            </div>
            <div>
              <dt>Applying for</dt>
              <dd>{status.grade_level}</dd>
            </div>
            {status.intake && (
              <div>
                <dt>Intake</dt>
                <dd>{status.intake}</dd>
              </div>
            )}
          </dl>

          <div className="ws-notice">
            <p className="ws-eyebrow">Where it stands</p>
            <p className="ws-apply-status">{status.status_label}</p>
            <p style={{ marginTop: "0.5rem" }}>{status.message}</p>
          </div>

          {status.note && (
            <div>
              <h2 className="ws-h3">Message from the school</h2>
              <p className="ws-apply-pre" style={{ marginTop: "0.5rem" }}>
                {status.note}
              </p>
            </div>
          )}

          <p className="ws-muted">
            Sent on <time dateTime={status.submitted_on}>{siteDate(status.submitted_on)}</time>
            {status.updated_on && (
              <>
                . Updated on <time dateTime={status.updated_on}>{siteDate(status.updated_on)}</time>
              </>
            )}
            .
          </p>

          <p className="ws-help">
            Keep the link to this page private. Anyone who has it can see where this application stands.
          </p>
        </div>
      </section>
    </>
  );
}

export function StatusNotFound({ unavailable = false }: { /** The school's records could not be reached just now. */ unavailable?: boolean }) {
  return (
    <section className="ws-section" data-bg="none" data-width="narrow" data-spacing="large" style={{ textAlign: "center" }}>
      <div className="ws-inner">
        <h1 className="ws-h1">{unavailable ? "Please try again shortly" : "Application not found"}</h1>
        <p className="ws-lead" style={{ marginTop: "1rem" }}>
          {unavailable
            ? "We can't show this application right now. Open the link again in a few minutes."
            : "We couldn't find that application. Check the link in the email the school sent you."}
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
