"""Paystack (https://paystack.com/docs/api/): the hosted payment page.

- Start: ``POST /transaction/initialize`` → ``authorization_url``, where the
  payer picks Mobile Money or a card on Paystack's own page.
- Confirm: ``GET /transaction/verify/:reference``. A webhook says something
  happened; this says what (amount, currency, fee, channel).
- Webhooks are signed: ``x-paystack-signature`` is the HMAC-SHA512 of the
  raw body with the secret key, hex.
- Refunds: ``POST /refund`` (``transaction``, ``amount`` in the minor unit,
  ``merchant_note``), ``GET /refund/:id``.
- Payouts: ``GET /settlement`` and ``GET /settlement/:id/transactions``.

Every amount is in the minor unit (pesewas). ``_transport`` lets tests
answer for Paystack with ``httpx.MockTransport``.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import date, datetime
from typing import Any

import httpx

from . import GatewayError, Payout, PayoutTxn, RefundResult, StartResult, VerifyResult

BASE_URL = "https://api.paystack.co"
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
#: Tests set this to an ``httpx.MockTransport``.
_transport: httpx.BaseTransport | None = None

PAGE = 100
#: At most this many pages of payouts or of one payout's transactions.
MAX_PAGES = 20


def _parse_dt(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _parse_date(value: Any) -> date | None:
    dt = _parse_dt(value)
    if dt is not None:
        return dt.date()
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class PaystackGateway:
    label = "Paystack"
    currencies = frozenset({"GHS", "NGN", "KES", "ZAR", "USD"})

    def __init__(self, secret_key: str):
        self._secret = secret_key
        self.test_mode = secret_key.startswith("sk_test_")

    # ── HTTP ──────────────────────────────────────────────────────────────

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=BASE_URL,
            timeout=TIMEOUT,
            transport=_transport,
            headers={
                "Authorization": f"Bearer {self._secret}",
                "Content-Type": "application/json",
            },
        )

    def _call(self, method: str, path: str, **kwargs) -> dict:
        try:
            with self._client() as client:
                response = client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise GatewayError(
                f"Paystack did not answer ({exc.__class__.__name__}). Try again "
                "in a minute."
            ) from exc
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code == 401:
            raise GatewayError(
                "Paystack refused the secret key. Check it in Fees → Configuration "
                "→ Online payments."
            )
        if response.status_code >= 400 or not body.get("status", False):
            message = body.get("message") if isinstance(body, dict) else None
            raise GatewayError(
                f"Paystack said: {message}"
                if message
                else f"Paystack answered with an error ({response.status_code})."
            )
        return body

    # ── Payments ──────────────────────────────────────────────────────────

    def start(
        self,
        *,
        reference: str,
        amount_minor: int,
        currency: str,
        email: str,
        return_url: str,
        cancel_url: str,
        description: str,
    ) -> StartResult:
        body = self._call(
            "POST",
            "/transaction/initialize",
            json={
                "email": email,
                "amount": amount_minor,
                "currency": currency,
                "reference": reference,
                "callback_url": return_url,
                "channels": ["mobile_money", "card"],
                "metadata": {
                    "cancel_action": cancel_url,
                    "custom_fields": [
                        {
                            "display_name": "For",
                            "variable_name": "description",
                            "value": description,
                        }
                    ],
                },
            },
        )
        url = (body.get("data") or {}).get("authorization_url")
        if not url:
            raise GatewayError("Paystack gave no payment page to go to.")
        return StartResult(redirect_url=url)

    def verify(self, reference: str) -> VerifyResult:
        try:
            body = self._call("GET", f"/transaction/verify/{reference}")
        except GatewayError as exc:
            # Never opened: Paystack doesn't know the reference yet.
            if "not found" in str(exc).lower():
                return VerifyResult(outcome="pending", raw_status="not_found")
            raise
        data = body.get("data") or {}
        raw = str(data.get("status") or "")
        outcome = {"success": "success", "failed": "failed", "reversed": "failed"}.get(
            raw, "pending"
        )
        customer = data.get("customer") or {}
        name = " ".join(
            p for p in (customer.get("first_name"), customer.get("last_name")) if p
        ).strip()
        return VerifyResult(
            outcome=outcome,
            raw_status=raw,
            amount_minor=_int(data.get("amount")),
            currency=(data.get("currency") or "").upper() or None,
            provider_txn_id=str(data["id"]) if data.get("id") is not None else None,
            channel=data.get("channel"),
            fee_minor=_int(data.get("fees")),
            paid_at=_parse_dt(data.get("paid_at") or data.get("paidAt")),
            payer_name=name or None,
        )

    # ── Refunds ───────────────────────────────────────────────────────────

    @staticmethod
    def _refund_outcome(raw: str) -> str:
        return {"processed": "processed", "failed": "failed"}.get(raw, "pending")

    def refund(self, reference: str, amount_minor: int, note: str) -> RefundResult:
        body = self._call(
            "POST",
            "/refund",
            json={
                "transaction": reference,
                "amount": amount_minor,
                "merchant_note": note[:200],
            },
        )
        data = body.get("data") or {}
        refund_id = data.get("id")
        return RefundResult(
            provider_refund_id=str(refund_id) if refund_id is not None else None,
            outcome=self._refund_outcome(str(data.get("status") or "")),
        )

    def refund_status(self, provider_refund_id: str) -> RefundResult:
        body = self._call("GET", f"/refund/{provider_refund_id}")
        data = body.get("data") or {}
        return RefundResult(
            provider_refund_id=provider_refund_id,
            outcome=self._refund_outcome(str(data.get("status") or "")),
        )

    # ── Payouts ───────────────────────────────────────────────────────────

    def _pages(self, path: str, params: dict) -> list[dict]:
        rows: list[dict] = []
        for page in range(1, MAX_PAGES + 1):
            body = self._call(
                "GET", path, params={**params, "perPage": PAGE, "page": page}
            )
            data = body.get("data") or []
            rows.extend(d for d in data if isinstance(d, dict))
            meta = body.get("meta") or {}
            count = _int(meta.get("pageCount")) or 1
            if page >= count or len(data) < PAGE:
                break
        return rows

    def payouts(self, date_from: date, date_to: date) -> list[Payout]:
        out: list[Payout] = []
        rows = self._pages(
            "/settlement",
            {"from": date_from.isoformat(), "to": date_to.isoformat()},
        )
        for row in rows:
            pid = row.get("id")
            if pid is None:
                continue
            txns = [
                PayoutTxn(
                    reference=str(t.get("reference") or ""),
                    amount_minor=_int(t.get("amount")) or 0,
                    fee_minor=_int(t.get("fees")) or 0,
                )
                for t in self._pages(f"/settlement/{pid}/transactions", {})
            ]
            paid = _int(row.get("effective_amount"))
            if paid is None:
                paid = _int(row.get("total_amount"))
            out.append(
                Payout(
                    provider_id=str(pid),
                    settled_on=_parse_date(
                        row.get("settlement_date") or row.get("settled_at")
                    ),
                    status=str(row.get("status") or ""),
                    currency=(row.get("currency") or "").upper() or None,
                    paid_minor=paid,
                    transactions=txns,
                )
            )
        return out

    # ── Keys and webhooks ─────────────────────────────────────────────────

    def check_keys(self) -> None:
        self._call("GET", "/balance")

    def signature_ok(self, body: bytes, signature: str | None) -> bool:
        if not signature:
            return False
        expected = hmac.new(self._secret.encode(), body, hashlib.sha512).hexdigest()
        return hmac.compare_digest(expected, signature.strip())
