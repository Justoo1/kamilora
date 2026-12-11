"""Which channel an alarm transition earns.

Written after a real incident: on 2026-10-09 the module sent ~82 emails in a
single morning and exhausted the Resend free tier (100/day) for the whole
platform — password resets and OTPs included. Every one of them said
"[RESOLVED] Logger back online".

Three amplifiers compounded, and this module addresses the third while
``services/notify.py`` handles the first two:

1. **Fan-out by device.** A fleet-wide cause — a credential, a vendor outage, a
   network blip — opens one alarm *per logger*. 32 loggers is 32 alarms for one
   event, and when they recover, 32 more.
2. **Fan-out by recipient.** Every company admin is a recipient, so everything
   above multiplies again.
3. **Every transition weighted equally.** open, re-notify and resolve all sent
   a full email. "Logger back online" is the single least actionable sentence
   this module can produce, and it was the entire flood.

The fix is not "send less and hope". Nothing is dropped: every transition still
writes its alarm row, still pushes over SSE, and still appears in-app. What
changes is only *which ones interrupt a person by email*.

The sorting principle is *would somebody get out of a chair for this?*

* A room holding animals is out of its temperature band → yes, immediately.
* Eleven loggers stopped reporting → yes, but as one message about the fleet,
  not eleven about loggers.
* A logger started reporting again → no. That is good news, and good news can
  wait for the digest or for somebody to open the page.
"""

from __future__ import annotations

import enum

from .enums import AlarmKind, AlarmSeverity


class Channel(str, enum.Enum):
    """How hard a transition is allowed to push.

    Every channel includes the in-app SSE push and the alarm record — those are
    free and always happen. The channel only decides the *email*.
    """

    #: Its own email, now. Reserved for things that need somebody out of a
    #: chair, and the only channel that may spend from the critical reserve.
    email_immediate = "email_immediate"
    #: Folded into the next digest — one email per company per flush window,
    #: however many events it carries.
    digest = "digest"
    #: SSE and the alarm record only. Visible on the page, never in an inbox.
    in_app_only = "in_app_only"


class Transition(str, enum.Enum):
    """What happened to the alarm."""

    opened = "opened"
    continuing = "continuing"
    resolved = "resolved"


def channel_for(
    *,
    kind: AlarmKind,
    severity: AlarmSeverity,
    transition: Transition,
) -> Channel:
    """The channel this transition earns.

    Pure and total — no I/O, no config, no clock. That is deliberate: this is
    the one place the "what interrupts a person" decision is made, and it has
    to be reviewable and testable on its own. Rate limiting and the daily
    budget live in ``services/notify.py`` and are a separate concern; this
    function answers "what does this event deserve", that one answers "what can
    we still afford".
    """
    # ── A silent logger ───────────────────────────────────────────────────
    if kind is AlarmKind.device_offline:
        if transition is Transition.resolved:
            # The entire 2026-10-09 flood. A logger that has started reporting
            # again needs no action from anyone, and the page already shows it.
            return Channel.in_app_only
        # Opened or continuing. Genuinely serious — while a logger is offline
        # nothing is monitoring that room — but it is also the transition most
        # prone to fleet-wide fan-out, and one digest naming eleven loggers is
        # both less noise AND more informative than eleven separate emails,
        # because it shows the shape of the outage.
        return Channel.digest

    # ── A threshold excursion ─────────────────────────────────────────────
    if transition is Transition.resolved:
        # Worth recording and worth reading, not worth interrupting for. The
        # excursion is over by definition.
        return Channel.digest

    if severity is AlarmSeverity.critical:
        # Opened or still open, and critical: a room with animals in it is out
        # of band. This is the case the whole module exists for and it is never
        # batched, never delayed, and may spend the reserve.
        return Channel.email_immediate

    # Warning or info, opened or continuing. Real, but it can travel with
    # whatever else happened in the same window.
    return Channel.digest


def is_critical(kind: AlarmKind, severity: AlarmSeverity) -> bool:
    """Whether this event may draw on the reserved critical email budget.

    Narrower than ``severity is critical`` on purpose: ``device_offline`` is
    always stamped critical (see ``alarms.device_offline_severity``) because an
    unreachable logger could be hiding anything — but it is exactly the event
    that arrives 32 at a time, so letting it into the reserve would defeat the
    reserve's only job, which is making sure a genuine excursion still gets out
    on a day something else has been noisy.
    """
    return severity is AlarmSeverity.critical and kind is not AlarmKind.device_offline
