"""Dry-run report for the auto catalog (Tier 0).

Prints, per module: the effective policy, Tier 2 coverage, every exposed
operation, every withheld operation and every ignored route — each with the
reason. Read-only: builds the internal app, touches no database.

    make ai-catalog                      # full report
    make ai-catalog m=deviation_tracker  # one module
    make ai-catalog-snapshot             # rewrite the checked-in snapshot
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

SNAPSHOT_PATH = (
    Path(__file__).resolve().parents[4]
    / "tests"
    / "api"
    / "v1"
    / "ai_assistant"
    / "snapshots"
    / "ai_catalog.json"
)


def _tier2(module: str) -> str:
    from .tools.discovery import APP_META

    meta = APP_META.get(module)
    if meta is None:
        return "none"
    parts = [f"{len(meta.tool_names)} tools"]
    if meta.search:
        parts.append("AI_APP_SEARCH")
    if meta.entity_keys:
        parts.append("entities=" + ",".join(sorted(e for _, e in meta.entity_keys)))
    return ", ".join(parts)


def render(catalog, only: str | None = None) -> str:
    from .tools.discovery import ensure_discovered
    from .tools.policy import AUTO_WRITES_ENABLED, MAX_AUTO_LIMIT

    ensure_discovered()
    lines: list[str] = []
    totals: Counter = Counter()
    lines.append(
        f"AUTO CATALOG — writes enabled for: {sorted(AUTO_WRITES_ENABLED) or 'none'}; "
        f"row cap {MAX_AUTO_LIMIT}"
    )
    for module in catalog.modules.values():
        if only and module.module != only:
            continue
        ops = module.operations()
        totals["exposed"] += len(ops)
        totals["withheld"] += len(module.withheld)
        totals["ignored"] += len(module.ignored)
        lines.append("")
        lines.append("=" * 78)
        lines.append(
            f"{module.module}  ({module.label})  policy={module.policy_access.name.lower()}"
            f"  effective={module.access.name.lower()}"
            f"  data_class={module.data_class.name.lower()}  tier2={_tier2(module.module)}"
        )
        lines.append(
            f"  exposed {len(ops)} · withheld {len(module.withheld)} · ignored {len(module.ignored)}"
        )
        if ops:
            lines.append("  EXPOSED")
            for op in ops:
                extra = ""
                if op.kind == "list":
                    extra = f"  search={op.search_param or '-'}"
                    if op.filters:
                        extra += f"  filters={','.join(p.name for p in op.filters)}"
                if op.body_model is not None:
                    extra = f"  required={','.join(op.required_fields) or '-'}"
                lines.append(
                    f"    {op.kind:<6} {op.entity:<28} {op.method:<5} {op.path}"
                    f"  [{op.permission.describe()}]{extra}"
                )
        if module.withheld:
            lines.append("  WITHHELD")
            for w in module.withheld:
                op = w.operation
                lines.append(
                    f"    {op.kind:<6} {op.entity:<28} {op.method:<5} {op.path}  — {w.reason}"
                )
        if module.ignored:
            lines.append("  IGNORED")
            for ig in module.ignored:
                lines.append(f"    {ig.method:<6} {ig.path}  — {ig.reason}")
    lines.append("")
    lines.append(
        f"TOTAL exposed {totals['exposed']} · withheld {totals['withheld']} · "
        f"ignored {totals['ignored']}"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--module", "-m", default=None)
    parser.add_argument("--json", action="store_true", help="print the snapshot JSON")
    parser.add_argument(
        "--write-snapshot", action="store_true", help=f"rewrite {SNAPSHOT_PATH}"
    )
    parser.add_argument(
        "--references",
        action="store_true",
        help="print the reference-prefix → module map and any collisions",
    )
    args = parser.parse_args(argv)

    from .internal_app import build_internal_app
    from .tools.catalog import build_catalog, snapshot

    if args.references:
        from .references import all_claims, collisions, prefix_map, render_collisions

        claims = all_claims()
        print("REFERENCE PREFIX → MODULE")
        for prefix, modules in prefix_map(claims).items():
            flag = "   ← COLLISION" if len(modules) > 1 else ""
            print(f"  {prefix:<10} {', '.join(modules)}{flag}")
        found = collisions(claims)
        print("\nCOLLISIONS" if found else "\nno collisions")
        if found:
            print(render_collisions(found))
        return 1 if found else 0

    catalog = build_catalog(build_internal_app())
    if args.write_snapshot:
        SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT_PATH.write_text(json.dumps(snapshot(catalog), indent=2) + "\n")
        print(f"wrote {SNAPSHOT_PATH}")
        return 0
    if args.json:
        print(json.dumps(snapshot(catalog), indent=2))
        return 0
    print(render(catalog, args.module))
    return 0


if __name__ == "__main__":
    sys.exit(main())
