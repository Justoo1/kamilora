"""AI Administrative Assistant — natural-language queries and workflows.

Phase 0 scaffolding (see docs/AI_ASSISTANT_ARCHITECTURE.md for the full
design). What exists now: conversation CRUD, the SSE event stream, the four
tables, RBAC, the dedicated `ai` Celery queue, and config plumbing. The agent
engine (provider abstraction, tool registry, agent loop) lands in Phase 1 —
until then `tasks.run_turn` is an honest stub that reports the engine as
unavailable over the same event pipeline the real one will use, so the
scaffold is testable end-to-end.

Why a module and not a microservice: the environmental module's docstring
makes the argument — a dedicated Celery queue + worker container buys the
isolation a side-car was buying, for three lines instead of a second
deployable in four regions. The same reasoning holds here, with one addition:
an in-process agent can call accounting/facility service functions directly
and inherit their keyword-only ``company_id`` tenancy, instead of inventing a
service-to-service auth scheme the platform doesn't have.

Security model in one line: the ``ai_assistant`` app grants only the right to
*talk to* the assistant; every tool the agent may call re-checks the user's
own permission for the underlying app (``accounting.read``,
``facility.create``, …), so the assistant never amplifies authority.

Everything ships dark behind ``FEATURE_AI_ASSISTANT`` (default false): the
router mounts and conversations can be managed, but the message endpoint —
the only thing that spends tokens — returns 403 until the flag is on.
"""
