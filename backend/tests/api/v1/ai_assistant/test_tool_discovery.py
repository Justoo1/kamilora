"""v2 §A1 — per-module tool discovery, and the CI conformance guard that
keeps every module team's ai_tools.py honest.

Discovery: tools live in ``api/v1/<module>/ai_tools.py`` and are found by a
lazy walker, not imported by the assistant package. Conformance: every
DISCOVERED tool has a flat schema, carries no tenant/identity field, bounds
its list results, and (if mutating) ships a previewer — and the guard fails
loudly when fed a deliberately bad spec.
"""

import subprocess
import sys
import textwrap
import uuid
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict, Field

from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools import build_registry
from api.v1.ai_assistant.tools.discovery import (
    APP_META,
    collect_ai_tools,
    discovered_tool_names,
)
from api.v1.ai_assistant.tools.registry import (
    _TOOLS,
    MAX_TOOLS_PER_APP,
    ToolSpec,
    get_tool,
    tool,
)

ACCOUNTING_TOOLS = {
    "search_accounting",
    "query_journal_entries",
    "get_journal_entry",
    "list_transactions",
    "generate_financial_report",
    "suggest_bank_matches",
}
FACILITY_TOOLS = {
    "check_room_availability",
    "list_reservations",
    "get_reservation",
    "transition_reservation",
}
QADM_TOOLS = {
    "search_qadm",
    "list_qadm_records",
    "get_qadm_record",
}


def _ctx(groups: list[dict], *, is_admin: bool = False) -> ToolContext:
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        is_admin=is_admin,
        conversation_id=uuid.uuid4(),
        groups=groups,
    )


def _write_fake_package(root: Path, module: str, ai_tools_source: str, init: str = ""):
    """A throwaway ``<pkg>/<module>/ai_tools.py`` the walker can discover."""
    pkg = root / f"fakeapps_{uuid.uuid4().hex[:6]}"
    (pkg / module).mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / module / "__init__.py").write_text(init)
    (pkg / module / "ai_tools.py").write_text(textwrap.dedent(ai_tools_source))
    return pkg


def _forget(pkg_name: str, module: str, *tool_names: str):
    for name in tool_names:
        _TOOLS.pop(name, None)
    APP_META.pop(module, None)
    for key in list(sys.modules):
        if key == pkg_name or key.startswith(f"{pkg_name}."):
            sys.modules.pop(key)


ZETA_SOURCE = """
    from pydantic import BaseModel, Field
    from api.v1.ai_assistant.tools.registry import tool

    AI_APP_LABEL = "Zeta"
    AI_APP_DESCRIPTION = "Zeta things, for the test."
    AI_APP_ALIASES = ["zed"]

    class ListZetaParams(BaseModel):
        limit: int = Field(default=10, ge=1, le=50)

    @tool(
        name="list_zeta_things",
        description="Lists zeta things.",
        required_permission=("zeta", ["read"]),
    )
    def list_zeta_things(db, params: ListZetaParams, *, ctx):
        return []
"""


class TestDiscovery:
    def test_accounting_and_facility_tools_come_from_their_modules(self):
        names = discovered_tool_names()
        assert names >= ACCOUNTING_TOOLS | FACILITY_TOOLS | QADM_TOOLS
        assert APP_META["accounting"].label == "Accounting"
        assert APP_META["facility"].label == "Facility"
        assert APP_META["qadm"].label == "Quality Assurance (QADM)"
        assert APP_META["accounting"].tool_names == ACCOUNTING_TOOLS
        assert APP_META["facility"].tool_names == FACILITY_TOOLS
        assert APP_META["qadm"].tool_names == QADM_TOOLS
        # All three register an AI_APP_SEARCH handler for search_records.
        for app in ("accounting", "facility", "qadm"):
            assert APP_META[app].search is not None, app
        spec = get_tool("check_room_availability")
        assert spec is not None
        assert spec.handler.__module__ == "api.v1.facility.ai_tools"
        assert get_tool("search_accounting").handler.__module__ == (
            "api.v1.accounting.ai_tools"
        )

    def test_assistant_package_imports_no_business_module(self):
        """The one-way dependency, checked at the source level: nothing under
        ai_assistant/tools names another api.v1 module."""
        import api.v1.ai_assistant.tools as tools_pkg

        for path in Path(tools_pkg.__file__).parent.glob("*.py"):
            for line in path.read_text().splitlines():
                stripped = line.strip()
                if stripped.startswith(("from api.v1.", "import api.v1.")):
                    assert stripped.startswith(
                        ("from api.v1.ai_assistant", "import api.v1.ai_assistant")
                    ), f"{path.name}: {stripped}"

    def test_discovery_is_lazy_not_at_import_time(self):
        """Importing the assistant's tool package must not drag business
        modules in — a fresh interpreter proves it."""
        import api

        app_dir = Path(api.__file__).parent.parent
        code = (
            "import sys\n"
            "import api.v1.ai_assistant.tools\n"
            "assert 'api.v1.accounting.ai_tools' not in sys.modules\n"
            "assert 'api.v1.facility.ai_tools' not in sys.modules\n"
            "from api.v1.ai_assistant.tools.discovery import ensure_discovered\n"
            "ensure_discovered()\n"
            "assert 'api.v1.facility.ai_tools' in sys.modules\n"
            "print('lazy-ok')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=app_dir,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        assert "lazy-ok" in proc.stdout

    def test_throwaway_module_is_discovered_and_permission_filtered(
        self, tmp_path, monkeypatch
    ):
        pkg = _write_fake_package(tmp_path, "zeta", ZETA_SOURCE)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            found = collect_ai_tools(pkg.name)
            assert set(found) == {"zeta"}
            assert found["zeta"].tool_names == {"list_zeta_things"}
            assert APP_META["zeta"].aliases == ("zed",)
            assert APP_META["zeta"].description == "Zeta things, for the test."

            permitted = {
                s.name
                for s in build_registry(
                    _ctx([{"app_name": "zeta", "permissions": "read"}])
                )
            }
            assert "list_zeta_things" in permitted

            other = {
                s.name
                for s in build_registry(
                    _ctx([{"app_name": "accounting", "permissions": "read"}])
                )
            }
            assert "list_zeta_things" not in other
            assert "list_zeta_things" not in {s.name for s in build_registry(_ctx([]))}
        finally:
            _forget(pkg.name, "zeta", "list_zeta_things")

    def test_module_without_label_is_invisible_to_list_apps(
        self, tmp_path, monkeypatch
    ):
        source = ZETA_SOURCE.replace('    AI_APP_LABEL = "Zeta"\n', "")
        pkg = _write_fake_package(tmp_path, "zeta", source)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            found = collect_ai_tools(pkg.name)
            assert found == {}
            assert "zeta" not in APP_META
            # The tool itself still registered — only the app metadata is missing.
            assert "list_zeta_things" in _TOOLS
        finally:
            _forget(pkg.name, "zeta", "list_zeta_things")

    def test_broken_ai_tools_import_is_skipped_not_fatal(self, tmp_path, monkeypatch):
        pkg = _write_fake_package(
            tmp_path, "zeta", "import this_module_does_not_exist_xyz\n"
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            assert collect_ai_tools(pkg.name) == {}
            assert "zeta" not in APP_META
        finally:
            _forget(pkg.name, "zeta")

    def test_region_gated_module_is_skipped(self, tmp_path, monkeypatch):
        from core.config import config

        monkeypatch.setattr(config, "REGION", "us")
        pkg = _write_fake_package(
            tmp_path, "zeta", ZETA_SOURCE, init='ENABLED_REGIONS = {"ke"}\n'
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            assert collect_ai_tools(pkg.name) == {}
            assert "list_zeta_things" not in _TOOLS
        finally:
            _forget(pkg.name, "zeta", "list_zeta_things")


# ── The conformance guard ────────────────────────────────────────────────────

_FORBIDDEN_SCHEMA_KEYS = {"$ref", "$defs", "oneOf", "allOf"}
_FORBIDDEN_PROPERTY_NAMES = {"company_id", "user_id", "user"}
_LIST_SHAPED_PREFIXES = ("list_", "query_", "search_")


def conformance_violations(spec: ToolSpec, parameters: dict | None = None) -> list[str]:
    """Every rule a module's ai_tools.py must satisfy, as a list of human-
    readable violations (empty = conforming). ``parameters`` overrides the
    spec's own flattened schema so the guard itself can be tested on raw
    input."""
    params = parameters if parameters is not None else spec.definition().parameters
    schema_keys: set[str] = set()
    property_names: set[str] = set()

    def walk(node, *, naming_properties: bool = False) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            if naming_properties:
                property_names.add(key)
                walk(value)
            else:
                schema_keys.add(key)
                walk(value, naming_properties=(key == "properties"))

    walk(params)
    violations: list[str] = []
    if not spec.description.strip():
        violations.append("empty description")
    if params.get("type") != "object":
        violations.append("parameters must be a JSON-schema object")
    nested = sorted(schema_keys & _FORBIDDEN_SCHEMA_KEYS)
    if nested:
        violations.append(f"schema is not flat — uses {', '.join(nested)}")
    leaked = sorted(property_names & _FORBIDDEN_PROPERTY_NAMES)
    if leaked:
        violations.append(
            f"schema exposes tenant/identity field(s) {', '.join(leaked)} — "
            "these are injected from ToolContext, never from the model"
        )
    if spec.mutating and spec.previewer is None:
        violations.append("mutating tool has no previewer")
    top_properties = params.get("properties", {})
    is_list_shaped = spec.name.startswith(_LIST_SHAPED_PREFIXES) or (
        "limit" in top_properties
    )
    # A prefix-named tool with NO parameters is an inherently bounded
    # enumeration (list_apps) — nothing a limit could cap.
    if is_list_shaped and not top_properties:
        is_list_shaped = False
    if is_list_shaped:
        limit = top_properties.get("limit")
        if limit is None:
            violations.append("list-shaped tool has no `limit` parameter")
        elif "maximum" not in limit:
            violations.append("`limit` is unbounded — use Field(le=...)")
    return violations


@pytest.mark.parametrize("name", sorted(discovered_tool_names()))
def test_discovered_tool_conforms(name):
    violations = conformance_violations(_TOOLS[name])
    assert not violations, f"{name}: " + "; ".join(violations)


@pytest.mark.parametrize(
    "name",
    [
        "list_apps",
        "open_app",
        "search_records",
        "get_model_schema",
        "create_record",
        "update_record",
    ],
)
def test_core_tool_conforms(name):
    """The assistant's own tools obey the same rules as module tools — notably
    the generic trio's `fields_data: object` must stay a flat schema."""
    violations = conformance_violations(_TOOLS[name])
    assert not violations, f"{name}: " + "; ".join(violations)


def test_every_discovered_tool_belongs_to_the_app_that_declared_it():
    """A module's ai_tools.py gates its tools on ITS OWN app's permission —
    that is what makes the permission app, list_apps grouping and the
    warm-start agree."""
    for app, meta in APP_META.items():
        for name in meta.tool_names:
            assert _TOOLS[name].app == app, (
                f"{name} is declared in api/v1/{app}/ai_tools.py but gated on "
                f"{_TOOLS[name].app!r}"
            )


def test_no_app_exceeds_the_per_app_tool_budget():
    for app, meta in APP_META.items():
        assert len(meta.tool_names) <= MAX_TOOLS_PER_APP, (
            f"{app} registers {len(meta.tool_names)} tools; the per-app budget "
            f"is {MAX_TOOLS_PER_APP} so one app always fits beside the core set"
        )


class TestGuardRejectsBadSpecs:
    """Acceptance 3: the guard must fail loudly on deliberately bad input."""

    @staticmethod
    def _spec(params_model, *, name="bad_tool", mutating=False, previewer=None):
        return ToolSpec(
            name=name,
            description="deliberately bad",
            params=params_model,
            required_permission=("accounting", ["read"]),
            handler=lambda db, params, *, ctx: None,
            mutating=mutating,
            previewer=previewer,
        )

    def test_nested_ref_schema(self):
        class P(BaseModel):
            x: str = ""

        raw = {
            "type": "object",
            "properties": {"line": {"$ref": "#/$defs/Line"}},
            "$defs": {"Line": {"type": "object"}},
        }
        found = conformance_violations(self._spec(P), parameters=raw)
        assert any("$ref" in v and "$defs" in v for v in found), found

    def test_discriminated_union_survives_flatten_and_is_rejected(self):
        """A real Pydantic shape that flatten_schema cannot make flat."""
        from typing import Annotated, Literal

        class Cat(BaseModel):
            kind: Literal["cat"]

        class Dog(BaseModel):
            kind: Literal["dog"]

        class P(BaseModel):
            pet: Annotated[Cat | Dog, Field(discriminator="kind")]

        found = conformance_violations(self._spec(P))
        assert any("not flat" in v for v in found), found

    def test_mutating_without_previewer(self):
        class P(BaseModel):
            x: str = ""

        found = conformance_violations(self._spec(P, mutating=True))
        assert "mutating tool has no previewer" in found
        # The decorator refuses it even earlier, at registration time.
        with pytest.raises(TypeError, match="needs a previewer"):

            @tool(
                name="bad_mutating",
                description="x",
                required_permission=("facility", ["create"]),
                mutating=True,
            )
            def bad_mutating(db, params: P, *, ctx):
                return None

        assert "bad_mutating" not in _TOOLS

    def test_tenant_field_in_schema(self):
        class P(BaseModel):
            company_id: str
            q: str = ""

        found = conformance_violations(self._spec(P))
        assert any("company_id" in v for v in found), found

    def test_unbounded_limit(self):
        class P(BaseModel):
            limit: int = 20

        found = conformance_violations(self._spec(P, name="list_things"))
        assert any("unbounded" in v for v in found), found

    def test_list_shaped_tool_without_limit(self):
        class P(BaseModel):
            q: str = ""

        found = conformance_violations(self._spec(P, name="search_things"))
        assert any("no `limit`" in v for v in found), found

    def test_schema_extra_oneof(self):
        class P(BaseModel):
            model_config = ConfigDict(
                json_schema_extra={"oneOf": [{"required": ["a"]}, {"required": ["b"]}]}
            )
            a: str = ""
            b: str = ""

        found = conformance_violations(self._spec(P))
        assert any("oneOf" in v for v in found), found

    def test_a_good_spec_passes(self):
        class P(BaseModel):
            q: str = Field(min_length=1, description="search text")
            limit: int = Field(default=5, ge=1, le=20)

        assert conformance_violations(self._spec(P, name="search_fine")) == []
