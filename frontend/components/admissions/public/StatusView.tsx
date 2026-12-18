/**
 * Where one application stands, as the family sees it on the school's site,
 * and what is shown when the link does not lead to one. No hooks: the status
 * page draws these on the server; only the fee's pay button
 * (`ApplicationFeePay.tsx`) runs in the browser.
 */

import type { PublicFee, PublicStatus } from "@/lib/admissions";
import { siteDate } from "@/lib/website-site";

import { PayApplicationFee, RefreshWhilePending } from "./ApplicationFeePay";

const money = (value: number, currency: string) =>
  `${currency} ${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** What the payer is charged on top of the fee when they bear the charge (as `chargeFor`). */
function chargeOn(fee: PublicFee): number {
  if (!fee.payer_bears_charge || !(fee.charge_percent > 0)) return 0;
  const cents = Math.round(fee.amount * 100);
  const totalCents = Math.ceil(Number((cents / (1 - fee.charge_percent / 100)).toFixed(6)));
  return (totalCents - cents) / 100;
}

function FeeSection({ fee, reference, token }: { fee: PublicFee; reference: string; token: string }) {
  const amount = money(fee.amount, fee.currency);
  const charge = chargeOn(fee);
  const payment = fee.payment;
  return (
    <div className="ws-notice">
      <p className="ws-eyebrow">Application fee</p>
      {fee.state === "paid" && <p>The {amount} application fee has been paid. Thank you.</p>}
      {fee.state === "waived" && <p>The school has waived the {amount} application fee. There is nothing to pay.</p>}
      {fee.state === "unpaid" && (
        <>
          {payment?.status === "pending" ? (
            <>
              <p>
                We are waiting for the payment provider to confirm your payment of{" "}
                {money(payment.total, payment.currency)}. This page updates by itself; you don&apos;t need to pay again.
              </p>
              <RefreshWhilePending />
            </>
          ) : (
            <>
              {payment && payment.status !== "paid" && (
                <p className="ws-error" role="status">
                  {payment.status === "problem"
                    ? `Your payment ${payment.reference} was received but needs checking by the school. Please don't pay again; the school will be in touch.`
                    : `Your payment ${payment.reference} didn't go through, and nothing was taken. You can try again.`}
                </p>
              )}
              <p style={{ marginTop: payment ? "0.5rem" : undefined }}>
                This school asks for an application fee of {amount}.
                {charge > 0 && <> A payment charge of {money(charge, fee.currency)} is added when you pay online.</>}
              </p>
              {fee.can_pay_online && !(payment && payment.status === "problem") ? (
                <div style={{ marginTop: "1rem" }}>
                  {fee.test_mode && (
                    <p className="ws-help" style={{ marginBottom: "0.5rem" }}>
                      Test mode: no real money is taken.
                    </p>
                  )}
                  <PayApplicationFee
                    reference={reference}
                    token={token}
                    label={`Pay ${money(fee.amount + charge, fee.currency)}`}
                  />
                </div>
              ) : (
                !payment && <p style={{ marginTop: "0.5rem" }}>Please contact the school to pay it.</p>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}

export function StatusView({ status, token }: { status: PublicStatus; token: string }) {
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

          {status.fee && <FeeSection fee={status.fee} reference={status.reference} token={token} />}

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
