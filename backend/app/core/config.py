import os
from collections.abc import Callable
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv

load_dotenv()


def _valid_fernet(value: str) -> str | None:
    """Return None if `value` is a valid Fernet key, else a reason string."""
    try:
        Fernet(value.encode())
        return None
    except Exception as exc:
        return f"not a valid Fernet key ({exc.__class__.__name__})"


# Secrets that must be explicitly set in the environment. Having a committed
# default here would mean prod silently runs with a publicly-known value.
# Name → optional validator (returns None if ok, else reason). Extend as needed.
_REQUIRED_SECRETS: dict[str, Callable[[str], str | None] | None] = {
    "SECRET_KEY": None,
    "ENCRYPTION_KEY": _valid_fernet,
    "DATABASE_URL": None,
    "ASYNC_DATABASE_URL": None,
}


def _validate_required_secrets(cfg: type) -> None:
    """Fail fast at import if any required secret is missing or malformed.

    Collects all problems in one pass so a misconfigured deploy sees every
    issue in a single log line instead of redeploy-fail-redeploy loops.
    """
    problems: list[str] = []
    for name, validator in _REQUIRED_SECRETS.items():
        value = (getattr(cfg, name, "") or "").strip()
        if not value:
            problems.append(f"  - {name}: not set")
            continue
        if validator is not None:
            reason = validator(value)
            if reason:
                problems.append(f"  - {name}: {reason}")
    if problems:
        raise RuntimeError(
            "Startup aborted — required secrets missing or invalid:\n"
            + "\n".join(problems)
            + "\n\nSet these as environment variables (or in your .env / "
            "secrets manager).\n"
            "Generate a Fernet-compatible key with:\n"
            '  python -c "from cryptography.fernet import Fernet; '
            'print(Fernet.generate_key().decode())"'
        )


ROOT_DIR = str(Path(__file__).resolve().parent.parent)

# create picture upload directory if not exists
UPLOAD_DIR = os.path.join(ROOT_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# create profile pictures in upload directory
PROFILE_PICS_DIR = os.path.join(UPLOAD_DIR, "profile_pics")
os.makedirs(PROFILE_PICS_DIR, exist_ok=True)


# ── Cloudflare R2 (file storage) ─────────────────────────────────────────────
R2_ACCOUNT_ID = os.getenv("R2_ACCOUNT_ID", "")
R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID", "")
R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY", "")
R2_BUCKET_NAME = os.getenv("R2_BUCKET_NAME", "kamilora-uploads")
# Public base URL for the bucket (custom domain or r2.dev subdomain)
R2_PUBLIC_URL = os.getenv("R2_PUBLIC_URL", "")


class Config:
    """Base configuration class."""

    # The product name users see in emails, messages and page titles.
    APP_NAME = os.getenv("APP_NAME", "Kamilora")
    DATABASE_URL = os.getenv("DATABASE_URL", "")
    ASYNC_DATABASE_URL = os.getenv("ASYNC_DATABASE_URL", "")
    SECRET_KEY = os.getenv("SECRET_KEY", "")

    # Bcrypt cost factor override. Unset in prod/dev — passlib/bcrypt fall
    # back to their own secure default. Tests set this to bcrypt's minimum
    # (4) since the cost is deliberately exponential and nearly every
    # auth-dependent test fixture hashes or verifies a password.
    BCRYPT_ROUNDS = os.getenv("BCRYPT_ROUNDS", "")

    # ── API root path ──────────────────────────────────────────────────────────
    # Tells FastAPI it's reachable behind a reverse-proxy prefix, so the
    # generated OpenAPI schema declares the right base URL — otherwise Swagger
    # UI's "Try it out" constructs requests against the bare path (e.g.
    # /auth/register) with no prefix, which 404s once nginx requires one.
    # Empty in local dev (backend is hit directly, no proxy prefix at all);
    # "/api" in staging/production (see infra/nginx/*.conf, which proxies
    # everything under /api/ to the backend). Does NOT change how routes are
    # registered/matched internally — those stay exactly as they are now.
    API_ROOT_PATH: str = os.getenv("API_ROOT_PATH", "")

    # CORS — accepts comma-separated string or JSON array from env
    _raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000")
    try:
        import json as _json

        ALLOWED_ORIGINS: list = _json.loads(_raw_origins)
    except (ValueError, TypeError):
        ALLOWED_ORIGINS: list = [o.strip() for o in _raw_origins.split(",")]

    # Rate limiting
    RATE_LIMIT_ENABLED: bool = os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"

    # CSRF protection
    CSRF_ENABLED: bool = os.getenv("CSRF_ENABLED", "true").lower() == "true"

    # ── IP Restriction
    IP_ALLOWLIST: str = os.getenv("IP_ALLOWLIST", "")
    TRUSTED_PROXY_COUNT: int = int(os.getenv("TRUSTED_PROXY_COUNT", "1"))

    # ── Azure AD SSO
    AZURE_CLIENT_ID: str = os.getenv("AZURE_CLIENT_ID", "")
    AZURE_CLIENT_SECRET: str = os.getenv("AZURE_CLIENT_SECRET", "")
    AZURE_TENANT_ID: str = os.getenv("AZURE_TENANT_ID", "")
    AZURE_REDIRECT_URI: str = os.getenv("AZURE_REDIRECT_URI", "")

    # Token Expiration
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(
        os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
    )
    REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))

    # Session limits (GLP: an unattended workstation must not stay signed in).
    # Idle: signed out after this long with no keyboard, mouse or touch in any
    # tab of the browser; the browser shows a countdown first, and the server
    # refuses to renew a session whose last activity is older (auth/service.py
    # refresh_access_token). Max: signed out this long after signing in,
    # whatever the activity. 0 turns either off. Validated in _check_session_limits.
    SESSION_IDLE_TIMEOUT_MINUTES: int = int(
        os.getenv("SESSION_IDLE_TIMEOUT_MINUTES", "30")
    )
    SESSION_IDLE_WARNING_SECONDS: int = int(
        os.getenv("SESSION_IDLE_WARNING_SECONDS", "60")
    )
    SESSION_MAX_HOURS: int = int(os.getenv("SESSION_MAX_HOURS", "24"))

    # Email one-time code as a second step on PASSWORD login (SSO is exempt —
    # Azure AD does its own MFA). On = POST /auth/token only checks the
    # password and emails a code; the session is issued by /auth/confirm-2fa.
    # The test suite turns it off (tests/conftest.py) so the hundreds of
    # fixtures that log in through /auth/token keep getting tokens directly.
    LOGIN_OTP_ENABLED: bool = os.getenv("LOGIN_OTP_ENABLED", "true").lower() == "true"
    # The old open `POST /auth/register`: an account that belongs to no
    # company. Off: many schools share one database (Phase 15), a new school
    # signs up through `/tenants/public/signup`, and staff are invited by
    # their school. An open account would only take someone's email address
    # before their school invites them. The test suite turns it on.
    SELF_REGISTRATION_ENABLED: bool = (
        os.getenv("SELF_REGISTRATION_ENABLED", "false").lower() == "true"
    )
    # How long a browser stays trusted (skips the sign-in code) after the user
    # ticks "Trust this browser" on a correct code. See auth/trusted_devices.py.
    TRUSTED_DEVICE_DAYS: int = int(os.getenv("TRUSTED_DEVICE_DAYS", "30"))

    # Email (Resend)
    RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
    EMAIL_FROM = os.getenv("EMAIL_FROM", "noreply@example.com")
    FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
    # Online payments (api/v1/online_payments): the "Sandbox" provider, a
    # pretend gateway whose payment page is inside the app, for walking and
    # demonstrating the flow without gateway keys. Only ever in development:
    # APP_ENV is what the compose files set (development, staging,
    # production).
    ONLINE_PAYMENTS_SANDBOX: bool = (
        os.getenv("ONLINE_PAYMENTS_SANDBOX", "false").lower() == "true"
        and os.getenv("APP_ENV") == "development"
    )
    # Public websites (api/v1/website). SITE_BASE_DOMAIN is the domain a
    # company's free site address sits under ("sites.example.com" gives
    # stmarys.sites.example.com); blank = companies use their own domains
    # only. SITE_SCHEME is how those addresses are written in links and
    # checked ("http" for local development), and SITE_PORT the port written
    # after the hostname (local development only, where sites answer on the
    # dev server's port: 3100; blank = none). The Turnstile keys switch on
    # Cloudflare's visitor check on public forms; blank = the built-in checks
    # only.
    SITE_BASE_DOMAIN: str = os.getenv("SITE_BASE_DOMAIN", "").strip().lower().strip(".")
    SITE_SCHEME: str = os.getenv("SITE_SCHEME", "https").strip().lower() or "https"
    SITE_PORT: str = os.getenv("SITE_PORT", "").strip()
    TURNSTILE_SITE_KEY: str = os.getenv("TURNSTILE_SITE_KEY", "").strip()
    TURNSTILE_SECRET_KEY: str = os.getenv("TURNSTILE_SECRET_KEY", "").strip()
    # School timetable generation (school/services/timetable_solver.py): the
    # solver's threads. It runs on its own worker (queue `timetable`); two
    # threads do as well as eight on a school-sized timetable.
    TIMETABLE_SOLVER_THREADS: int = max(
        int(os.getenv("TIMETABLE_SOLVER_THREADS", "2")), 1
    )
    # Notification emails (chat reminders, calendar invites, alarms, digests…):
    # whether a kind an administrator has not switched on Settings → Technical
    # → Email Configuration is sent. Off: only sign-in emails (activation,
    # password reset, codes) and emails a user writes themselves go out until
    # an administrator turns a kind on. See core/email_settings.py. The test
    # suite turns it on so notification tests keep checking what is sent.
    EMAIL_NOTIFICATIONS_DEFAULT: bool = (
        os.getenv("EMAIL_NOTIFICATIONS_DEFAULT", "false").lower() == "true"
    )

    # Celery / Redis
    CELERY_BROKER_URL = os.getenv(
        "CELERY_BROKER_URL", "amqp://guest:guest@localhost:5672//"
    )
    CELERY_RESULT_BACKEND = os.getenv(
        "CELERY_RESULT_BACKEND", "redis://localhost:6379/1"
    )
    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    # encryption key for OTP secrets
    ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", "")

    # ── Region ───────────────────────────────────────────────────────────────
    # Identifies which regional deployment this instance belongs to: any
    # short code (it names the compose project and containers, kamilora-<code>).
    # Many schools share one regional stack (Phase 15); each school's own
    # country and time zone come from its company, so REGION is only the
    # fallback and the target of ``region_only`` gates.
    REGION: str = os.getenv("REGION", "us")

    # Local time zone for anything scheduled to a time of day a person reads
    # it at — the expiry digest goes out at 07:00 here, not 07:00 UTC (which is
    # 10:00 in Nairobi and the middle of the night in the US). Defaults from
    # REGION for the codes below, else UTC; set REGION_TIMEZONE (an IANA name)
    # for any other region, or e.g. for a US deployment not on Eastern time.
    REGION_TIMEZONE: str = os.getenv("REGION_TIMEZONE") or {
        "us": "America/New_York",
        "au": "Australia/Sydney",
        "uae": "Asia/Dubai",
        "ke": "Africa/Nairobi",
        "kenya": "Africa/Nairobi",
        "gh": "Africa/Accra",
        "ng": "Africa/Lagos",
        "za": "Africa/Johannesburg",
        "uk": "Europe/London",
    }.get(os.getenv("REGION", "us"), "UTC")

    # ── Monitoring (infra/monitoring/README.md) ───────────────────────────────
    # Error reports go to the self-hosted GlitchTip server through the Sentry
    # SDK. Unset = no error reporting (local dev, tests). Tracing stays off
    # (0.0) until we decide what sampling rate the monitoring server can carry.
    SENTRY_DSN: str = os.getenv("SENTRY_DSN", "")
    SENTRY_TRACES_SAMPLE_RATE: float = float(
        os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0") or 0
    )
    # Prometheus metrics are served on their own port, never on the app's own
    # router: nginx rewrites /api/<x> to /<x>, so a /metrics route would be
    # public at /api/metrics. The region's monitoring agent reaches this port
    # over the compose network only. Unset/0 = no metrics (local dev, tests).
    METRICS_PORT: int = int(os.getenv("METRICS_PORT", "0") or 0)

    # ── Slack support-ticket integration ───────────────────────────────────────
    # Each region runs its own Slack app/bot (all bots join the one shared
    # private channel) — these three are region-specific, set independently
    # per deployment. Unset = the support module degrades gracefully (tickets
    # still work in-app; the Slack side effect just fails and logs).
    SLACK_BOT_TOKEN: str = os.getenv("SLACK_BOT_TOKEN", "")
    SLACK_SIGNING_SECRET: str = os.getenv("SLACK_SIGNING_SECRET", "")
    SLACK_SUPPORT_CHANNEL_ID: str = os.getenv("SLACK_SUPPORT_CHANNEL_ID", "")

    # ── Onset environmental data loggers (HOBOlink / InTemp) ──────────────────
    # Deliberately NOT in _REQUIRED_SECRETS: a region with no data loggers must
    # still boot. Unset means the environmental module keeps serving stored
    # readings and only the poll task fails — permanently, marking the device
    # `not_configured` rather than retrying something retrying cannot fix.
    #
    # Onset migrated HOBOlink to LiCOR Cloud: the host is api.licor.cloud, the
    # endpoint /v1/data, and the response envelope keys the rows under "data"
    # (the old webservice.hobolink.com used "observation_list"). Auth is a
    # long-lived bearer token — the OAuth client_credentials flow is kept as a
    # fallback behind the same interface in case LiCOR starts requiring it.
    HOBOLINK_BASE_URL: str = os.getenv("HOBOLINK_BASE_URL", "https://api.licor.cloud")
    HOBOLINK_TOKEN: str = os.getenv("HOBOLINK_TOKEN", "")
    HOBOLINK_CLIENT_ID: str = os.getenv("HOBOLINK_CLIENT_ID", "")
    HOBOLINK_CLIENT_SECRET: str = os.getenv("HOBOLINK_CLIENT_SECRET", "")
    # `loggers=` takes a comma-separated list, so ~30 loggers cost 3 requests
    # rather than 30.
    #
    # Confirmed against a live LiCOR response on 2026-10-08: the vendor returns
    # `RateLimit-Limit: 60` with `RateLimit-Policy: 60;w=60` — 60 requests per
    # minute. At ~32 loggers batched 10-per-request that is 4 requests per */5
    # tick, so there is roughly an order of magnitude of headroom; a backfill chain
    # runs one chunk at a time and does not change that.
    #
    # What is still NOT confirmed is how many loggers one `loggers=` list accepts,
    # which is what this number actually controls. 10 is what the legacy
    # demonstrably ran with, which is why it stays tunable.
    HOBOLINK_BATCH_SIZE: int = int(os.getenv("HOBOLINK_BATCH_SIZE", "10"))
    INTEMP_BASE_URL: str = os.getenv(
        "INTEMP_BASE_URL", "https://webservice.intempconnect.com"
    )
    INTEMP_CLIENT_ID: str = os.getenv("INTEMP_CLIENT_ID", "")
    INTEMP_CLIENT_SECRET: str = os.getenv("INTEMP_CLIENT_SECRET", "")
    # ── Environmental alarm notifications ─────────────────────────────────
    # Sized against the Resend FREE tier: 100 emails/day for the WHOLE
    # platform, password resets and OTPs included. On 2026-10-09 this module
    # sent ~82 in one morning — all of them "[RESOLVED] Logger back online" —
    # and burned the day's quota for everything else.
    #
    # The master switch. Set false to stop every environmental email instantly
    # without touching monitoring: alarms still open, resolve, record and push
    # over SSE, and the page is unaffected. This is the lever to pull during an
    # incident, ahead of any deploy.
    ENVIRONMENTAL_EMAIL_ENABLED: bool = (
        os.getenv("ENVIRONMENTAL_EMAIL_ENABLED", "true").lower() == "true"
    )
    # Hard ceiling on environmental emails per company per UTC day. Deliberately
    # a third of the tier, not all of it — this module must not be able to
    # starve password resets no matter what the fleet does.
    ENVIRONMENTAL_EMAIL_DAILY_BUDGET: int = int(
        os.getenv("ENVIRONMENTAL_EMAIL_DAILY_BUDGET", "30")
    )
    # Of that budget, how many are held back for genuine excursions only.
    # Without a reserve, a noisy morning of warnings would leave nothing for the
    # 3pm critical — which is the one email in the whole module that matters.
    # `device_offline` cannot draw on this; see domain/notification_policy.py.
    ENVIRONMENTAL_EMAIL_CRITICAL_RESERVE: int = int(
        os.getenv("ENVIRONMENTAL_EMAIL_CRITICAL_RESERVE", "10")
    )
    # How often queued digest events are flushed as one summary email. 60
    # minutes means a fleet-wide outage costs at most one email an hour per
    # company, however many loggers it touches.
    ENVIRONMENTAL_DIGEST_INTERVAL_MINUTES: int = int(
        os.getenv("ENVIRONMENTAL_DIGEST_INTERVAL_MINUTES", "60")
    )

    # There is deliberately no ENVIRONMENTAL_RETENTION_DAYS here. One existed,
    # defaulting to 2557 (7 years, GLP), and nothing read it — which to an
    # auditor reads as a retention policy that is implemented. Removed rather
    # than left standing: environmental readings are retained indefinitely
    # today, which over-satisfies the 7-year minimum, and a purge cannot be
    # written until the hourly rollup lands or it destroys the only copy. See
    # the module docstring in api/v1/environmental/__init__.py.

    # ── Synapse live editing (api/v1/synapse/live_docs.py) ────────────────────
    # A Collabora Online container beside Kamilora. Empty = off: Word and Excel
    # attachments download as before. Three addresses because three parties
    # call each other: the browser loads the editor (COLLABORA_URL), Kamilora asks
    # the editor for its page address (COLLABORA_INTERNAL_URL, default the
    # same), and the editor fetches and saves files through Kamilora
    # (WOPI_BASE_URL, this backend as the editor's container reaches it).
    COLLABORA_URL: str = os.getenv("COLLABORA_URL", "").rstrip("/")
    COLLABORA_INTERNAL_URL: str = (
        os.getenv("COLLABORA_INTERNAL_URL", "").rstrip("/") or COLLABORA_URL
    )
    WOPI_BASE_URL: str = os.getenv("WOPI_BASE_URL", "").rstrip("/")
    COLLABORA_BLOCK_COPY: bool = (
        os.getenv("COLLABORA_BLOCK_COPY", "false").lower() == "true"
    )
    # True where the web server in front of Kamilora is set up by hand
    # (production): the feature stays off until the editor answers at
    # COLLABORA_URL, so a server without the /editor/ route keeps downloading
    # these files as before. See synapse/live_docs.py, _route_ready.
    COLLABORA_CHECK_ROUTE: bool = (
        os.getenv("COLLABORA_CHECK_ROUTE", "false").lower() == "true"
    )

    # ── AI Assistant (api/v1/ai_assistant) ────────────────────────────────────
    # Deliberately NOT in _REQUIRED_SECRETS: a deployment with no AI configured
    # must still boot. The module mounts regardless; FEATURE_AI_ASSISTANT below
    # gates the one endpoint that spends tokens. "Which provider answers" is
    # three-layered: AI_PROVIDER is the deployment default, a conversation can
    # pin a specific provider, and AI_PROVIDER_FALLBACKS is tried in order when
    # the default errors (completions only — tool executions are never retried
    # across providers). See docs/AI_ASSISTANT_ARCHITECTURE.md.
    AI_PROVIDER: str = os.getenv("AI_PROVIDER", "ollama")
    AI_PROVIDER_FALLBACKS: str = os.getenv("AI_PROVIDER_FALLBACKS", "")
    # Ollama: the base URL default matches the dev compose service name. The
    # model must be tool-capable (`ollama show <model>` lists "tools");
    # OLLAMA_NUM_CTX exists because Ollama's own default context is small
    # enough to silently truncate agent transcripts mid-conversation.
    OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "qwen2.5:14b")
    OLLAMA_NUM_CTX: int = int(os.getenv("OLLAMA_NUM_CTX", "16384"))
    # How long Ollama keeps the model in memory after a request. "-1" = keep
    # resident (recommended for a dedicated inference box: a cold CPU load of
    # a 7B model can blow AI_REQUEST_TIMEOUT_SECONDS before the first byte).
    OLLAMA_KEEP_ALIVE: str = os.getenv("OLLAMA_KEEP_ALIVE", "10m")
    # Ollama itself has NO authentication. When OLLAMA_BASE_URL points at a
    # remote box, keep it on a private network/VPN — or front it with a
    # reverse proxy that checks a bearer token and set this; unset sends no
    # Authorization header (a plain Ollama would ignore it anyway).
    OLLAMA_API_KEY: str = os.getenv("OLLAMA_API_KEY", "")
    # Cloudflare Access service token — set BOTH when OLLAMA_BASE_URL goes
    # through an Access-protected public hostname; unset sends neither header.
    OLLAMA_CF_ACCESS_CLIENT_ID: str = os.getenv("OLLAMA_CF_ACCESS_CLIENT_ID", "")
    OLLAMA_CF_ACCESS_CLIENT_SECRET: str = os.getenv(
        "OLLAMA_CF_ACCESS_CLIENT_SECRET", ""
    )
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    ANTHROPIC_MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-opus-5")
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_BASE_URL: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    # Agent-loop knobs (consumed from Phase 1; declared now so every region's
    # env is settled before the engine lands).
    AI_MAX_ITERATIONS: int = int(os.getenv("AI_MAX_ITERATIONS", "8"))
    AI_MAX_TOKENS: int = int(os.getenv("AI_MAX_TOKENS", "4096"))
    # Reply language + sampling. Small local models (qwen2.5-class) drift into
    # Thai/Chinese after long tool results: the system prompt pins this
    # language, and agent/language.py rewrites a final reply that comes back
    # in another script (English only — the check is Latin-script based). A
    # low temperature makes tool calls steadier and drift rarer; an empty
    # AI_TEMPERATURE falls back to 0.2.
    AI_REPLY_LANGUAGE: str = os.getenv("AI_REPLY_LANGUAGE") or "English"
    AI_TEMPERATURE: float = float(os.getenv("AI_TEMPERATURE") or "0.2")
    AI_REQUEST_TIMEOUT_SECONDS: float = float(
        os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "120")
    )
    AI_CONTEXT_BUDGET_TOKENS: int = int(os.getenv("AI_CONTEXT_BUDGET_TOKENS", "24000"))
    AI_TURN_SOFT_TIMEOUT: int = int(os.getenv("AI_TURN_SOFT_TIMEOUT", "240"))
    AI_DAILY_TURN_LIMIT_PER_USER: int = int(
        os.getenv("AI_DAILY_TURN_LIMIT_PER_USER", "100")
    )

    # Region-scoped feature flags — enable per-region via .env.production.
    FEATURE_MOBILE_MONEY: bool = (
        os.getenv("FEATURE_MOBILE_MONEY", "false").lower() == "true"
    )
    FEATURE_VAT_COMPLIANCE: bool = (
        os.getenv("FEATURE_VAT_COMPLIANCE", "false").lower() == "true"
    )
    FEATURE_GST: bool = os.getenv("FEATURE_GST", "false").lower() == "true"
    # SOP Tracker: optional reviewer sign-off step between submit and
    # approve. Off by default — sop_tracker stays mounted everywhere, this
    # just gates whether a version passes through `in_review` on its way to
    # `inqueue`. See api/v1/sop_tracker/services/versions.py.
    FEATURE_SOP_REVIEWER: bool = (
        os.getenv("FEATURE_SOP_REVIEWER", "false").lower() == "true"
    )
    # Test System Management / Veterinary Care: one switch per type of health
    # record on an animal, on unless set to false. A region that keeps no TB
    # tests sets FEATURE_TB_TEST_TAB=false and the type is not offered, has no
    # line on the clinical history and takes no new record; nothing is
    # deleted. See api/v1/test_management/record_types.py.
    FEATURE_BODY_TEMPERATURE_TAB: bool = (
        os.getenv("FEATURE_BODY_TEMPERATURE_TAB", "true").lower() == "true"
    )
    FEATURE_BLOOD_COLLECTION_TAB: bool = (
        os.getenv("FEATURE_BLOOD_COLLECTION_TAB", "true").lower() == "true"
    )
    FEATURE_WORMING_TAB: bool = (
        os.getenv("FEATURE_WORMING_TAB", "true").lower() == "true"
    )
    FEATURE_VACCINATION_TAB: bool = (
        os.getenv("FEATURE_VACCINATION_TAB", "true").lower() == "true"
    )
    FEATURE_TB_TEST_TAB: bool = (
        os.getenv("FEATURE_TB_TEST_TAB", "true").lower() == "true"
    )
    FEATURE_FECAL_TAB: bool = os.getenv("FEATURE_FECAL_TAB", "true").lower() == "true"
    FEATURE_PROCEDURE_TAB: bool = (
        os.getenv("FEATURE_PROCEDURE_TAB", "true").lower() == "true"
    )
    FEATURE_SUPPLEMENTATION_TAB: bool = (
        os.getenv("FEATURE_SUPPLEMENTATION_TAB", "true").lower() == "true"
    )
    FEATURE_VETERINARY_TREATMENT_TAB: bool = (
        os.getenv("FEATURE_VETERINARY_TREATMENT_TAB", "true").lower() == "true"
    )
    FEATURE_NOTABLE_EVENT_TAB: bool = (
        os.getenv("FEATURE_NOTABLE_EVENT_TAB", "true").lower() == "true"
    )
    FEATURE_BIRTH_RECORD_TAB: bool = (
        os.getenv("FEATURE_BIRTH_RECORD_TAB", "true").lower() == "true"
    )
    FEATURE_CAGE_MOVEMENT_TAB: bool = (
        os.getenv("FEATURE_CAGE_MOVEMENT_TAB", "true").lower() == "true"
    )
    FEATURE_PHYSICAL_EXAM_TAB: bool = (
        os.getenv("FEATURE_PHYSICAL_EXAM_TAB", "true").lower() == "true"
    )
    FEATURE_DENTAL_TAB: bool = os.getenv("FEATURE_DENTAL_TAB", "true").lower() == "true"
    # AI Assistant: off = the module stays mounted (conversations can even be
    # managed) but POST .../messages — the only call that spends tokens — is
    # 403. The whole feature ships dark until a region flips this.
    FEATURE_AI_ASSISTANT: bool = (
        os.getenv("FEATURE_AI_ASSISTANT", "false").lower() == "true"
    )

    # ── Enabled apps (per-region app launcher visibility) ─────────────────────
    # Comma-separated app IDs (must match frontend/lib/apps-registry.ts's
    # AppModule.id) that this region's deployment exposes in the app launcher.
    # Unset/empty = ALL apps enabled (safe default — an existing region that
    # hasn't set this yet isn't suddenly locked out of everything it had).
    # This caps EVERY user in this region, including admins — region reflects
    # what this deployment actually offers, not a permission an admin can
    # override. IDs must match frontend/lib/apps-registry.ts's AppModule.id
    # exactly (note: hyphenated, e.g. "sop-tracker" — NOT the underscored
    # "sop_tracker" app_name used for permissions elsewhere, a different ID
    # space for the same app). No implicit exemptions — if you want "dashboard"
    # or "settings" always visible, list them too.
    # Example, Kenya: ENABLED_APPS=dashboard,settings,sop-tracker,synapse
    _raw_enabled_apps = os.getenv("ENABLED_APPS", "")
    ENABLED_APPS: list[str] | None = (
        [a.strip() for a in _raw_enabled_apps.split(",") if a.strip()]
        if _raw_enabled_apps.strip()
        else None
    )


class DevelopmentConfig(Config):
    """Development configuration."""

    DEBUG = True


class ProductionConfig(Config):
    """Production configuration."""

    DEBUG = False


config = DevelopmentConfig if os.getenv("ENV") == "development" else ProductionConfig

_validate_required_secrets(config)


def _check_session_limits(cfg: type) -> None:
    """Refuse to start on session limits that cannot work, rather than run with
    a timeout nobody intended (a 1-minute idle limit signs everyone out while
    they read; a warning longer than the limit never lets the page settle)."""
    idle = cfg.SESSION_IDLE_TIMEOUT_MINUTES
    warning = cfg.SESSION_IDLE_WARNING_SECONDS
    problems = []
    if idle < 0 or 0 < idle < 5:
        problems.append("SESSION_IDLE_TIMEOUT_MINUTES must be 0 (off) or at least 5")
    if idle and not 10 <= warning < idle * 60:
        problems.append(
            "SESSION_IDLE_WARNING_SECONDS must be at least 10 and shorter "
            "than the idle timeout"
        )
    if cfg.SESSION_MAX_HOURS < 0:
        problems.append("SESSION_MAX_HOURS must be 0 (off) or more")
    if problems:
        raise RuntimeError("Invalid session limits: " + "; ".join(problems))


_check_session_limits(config)


def is_region(*regions: str) -> bool:
    """Return True if the current deployment REGION is one of the given codes.

    Usage in a controller or service:
        from core.config import is_region
        if is_region("ke"):
            # Kenya-specific logic
    """
    return config.REGION in regions
