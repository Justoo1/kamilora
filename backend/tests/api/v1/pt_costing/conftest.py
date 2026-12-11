"""Fixtures for Cost Estimate (``pt_costing``) API tests.

Mirrors ``chem_inventory``'s own ``conftest.py`` shape: a module-scoped tenant
matched by name (so parallel xdist workers, and other modules' test runs,
never collide with or corrupt each other's data), a module-scoped seed
fixture, and one role fixture per group in ``pt_costing/permissions.py``.

``pt_costing`` leans on two other modules for a working estimate:

- ``products`` — the quotation product (``use_in_quotation=True``) and the
  purchasable products a Direct Cost catalogue row points at. Created through
  ``products_services.insert_product_template`` directly (not committing, so
  each helper here commits once itself), the same low-level entry point the
  bulk CSV importer uses.
- ``sequences`` — the ``"est"`` code that numbers a new estimate
  ``EST/00042``.

None of ``pt_costing``'s own seed (``seed_pt_costing_for_company``) touches
Phases/Tasks/Direct Costs/the four PK lists — those are Manager-maintained
catalogue data with nothing to default, so fixtures below create them
directly against the ORM rather than pretending a seed provides them.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from core.security import generate_otp

BASE = "/pt_costing"


# ── Tenant + baseline seed ──────────────────────────────────────────────────


@pytest.fixture(scope="module")
def seeded_company(db):
    """The shared test tenant for this module's tests, matched by name so
    parallel xdist workers do not collide — and named distinctly from every
    other module's own tenant so test runs never corrupt each other's data."""
    from api.v1.company.models import Company

    existing = (
        db.query(Company)
        .filter(Company.company_name == "Kamilora Costing Test Tenant")
        .first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Kamilora Costing Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _seed_company_for_pt_costing(db, company) -> None:
    """Sequences (the ``est`` counter), products' own defaults (UoM/category,
    needed before ``insert_product_template`` will accept a product with no
    explicit ``uom_id``), and ``pt_costing``'s own four Study Types."""
    from api.v1.products.seed import seed_products_defaults
    from api.v1.pt_costing.seed import seed_pt_costing_for_company
    from api.v1.sequences.seed import seed_sequences_for_company

    seed_sequences_for_company(db, company.id)
    # Seeds every company's product defaults, not just this one — the same
    # call the inventory runbook tests already make; idempotent and commits
    # internally.
    seed_products_defaults(db)
    seed_pt_costing_for_company(db, company.id)
    db.commit()


@pytest.fixture(scope="module")
def seeded_pt_costing_config(db, seeded_company):
    _seed_company_for_pt_costing(db, seeded_company)
    return seeded_company


@pytest.fixture
def fresh_pt_company(db):
    """A brand-new tenant with no catalogue data yet — for the Build Costing
    structure test, which needs to know *exactly* which Direct Cost / Task
    rows exist (the shared tenant accumulates catalogue rows across every
    other test in this module, which would make the fixed cost_kind/phase
    ordering assertions depend on test execution order)."""
    from api.v1.company.models import Company

    company = Company(
        id=uuid.uuid4(), company_name=f"Kamilora Costing Fresh {uuid.uuid4().hex[:8]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)
    _seed_company_for_pt_costing(db, company)
    return company


# ── Auth: role headers ───────────────────────────────────────────────────────


def _make_user(client, db, company, *, slug: str, groups: list[tuple[str, str]]):
    """Register a verified user, assigned to ``company``, holding every
    ``(app_name, group_name)`` pair in ``groups``."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"ptc_{slug}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()

    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company.id

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name,
                SecurityGroup.name == group_name,
            )
            .first()
        )
        assert group is not None, (
            f"({app_name}, {group_name}) should be auto-synced at startup "
            "from APP_PERMISSIONS"
        )
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password, "user_id": user.id}


def _login(client, creds):
    response = client.post(
        "/auth/token",
        data={"username": creds["email"], "password": creds["password"]},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def make_pt_headers(client, db):
    """Factory: ``make_pt_headers(company, "Manager")`` — for the one test
    (Build Costing structure) that needs a role user outside the shared
    tenant. Every other role fixture below is a thin wrapper around this,
    bound to ``seeded_company``."""

    def _make(company, role_name: str, *, slug: str | None = None):
        creds = _make_user(
            client,
            db,
            company,
            slug=slug or role_name.lower().replace(" ", "_"),
            groups=[("pt_costing", role_name)],
        )
        return _login(client, creds)

    return _make


@pytest.fixture
def pt_user_headers(make_pt_headers, seeded_company):
    """read/create/update — may run an estimate through its whole lifecycle
    except delete, and cannot touch any catalogue list."""
    return make_pt_headers(seeded_company, "User")


@pytest.fixture
def pt_manager_headers(make_pt_headers, seeded_company):
    """+ delete, + configure (catalogue CRUD and Settings)."""
    return make_pt_headers(seeded_company, "Manager")


@pytest.fixture
def pt_super_user_headers(make_pt_headers, seeded_company):
    """+ adjust — the only role that can edit ``adj_percentage``."""
    return make_pt_headers(seeded_company, "Super User")


@pytest.fixture
def pt_outsider_headers(client, db, seeded_company):
    """A verified user with no pt_costing group at all — deny by default."""
    creds = _make_user(client, db, seeded_company, slug="outsider", groups=[])
    return _login(client, creds)


# ── Products: quotation product / purchasable product ───────────────────────


def _active_variant_id(template):
    variant = next((v for v in template.variants if v.active), None)
    assert variant is not None, "insert_product_template should yield a variant"
    return variant.id


@pytest.fixture
def make_quotation_product(db, seeded_pt_costing_config):
    """A service product flagged ``use_in_quotation=True`` — the only kind a
    Cost Estimate's ``quotation_product_id`` will accept."""
    from api.v1.products import services as products_services
    from api.v1.products.schemas import ProductTemplateCreate

    def _make(
        *, name: str | None = None, standard_price: Decimal = Decimal("0"), company=None
    ):
        cid = (company or seeded_pt_costing_config).id
        template = products_services.insert_product_template(
            db,
            cid,
            ProductTemplateCreate(
                name=name or f"Quotation Product {uuid.uuid4().hex[:8]}",
                type="service",
                use_in_quotation=True,
                sale_ok=True,
                purchase_ok=False,
                standard_price=standard_price,
            ),
        )
        db.commit()
        db.refresh(template)
        return _active_variant_id(template)

    return _make


@pytest.fixture
def make_purchasable_product(db, seeded_pt_costing_config):
    """A plain purchasable (``purchase_ok=True``) product — what a Direct
    Cost catalogue row's own ``product_id`` must point at, and is never
    flagged for quotation use."""
    from api.v1.products import services as products_services
    from api.v1.products.schemas import ProductTemplateCreate

    def _make(
        *, name: str | None = None, standard_price: Decimal = Decimal("0"), company=None
    ):
        cid = (company or seeded_pt_costing_config).id
        template = products_services.insert_product_template(
            db,
            cid,
            ProductTemplateCreate(
                name=name or f"Direct Cost Product {uuid.uuid4().hex[:8]}",
                type="consu",
                use_in_quotation=False,
                sale_ok=False,
                purchase_ok=True,
                standard_price=standard_price,
            ),
        )
        db.commit()
        db.refresh(template)
        return _active_variant_id(template)

    return _make


@pytest.fixture
def make_non_purchasable_product(db, seeded_pt_costing_config):
    """For the Direct Cost "must be purchasable" guard."""
    from api.v1.products import services as products_services
    from api.v1.products.schemas import ProductTemplateCreate

    def _make(*, name: str | None = None, company=None):
        cid = (company or seeded_pt_costing_config).id
        template = products_services.insert_product_template(
            db,
            cid,
            ProductTemplateCreate(
                name=name or f"Non Purchasable {uuid.uuid4().hex[:8]}",
                type="service",
                use_in_quotation=False,
                sale_ok=True,
                purchase_ok=False,
            ),
        )
        db.commit()
        db.refresh(template)
        return _active_variant_id(template)

    return _make


# ── Partner ──────────────────────────────────────────────────────────────────


@pytest.fixture
def make_partner(db, seeded_pt_costing_config):
    from api.v1.partners.models import Partner, PartnerType

    def _make(*, name: str | None = None, company=None):
        cid = (company or seeded_pt_costing_config).id
        partner = Partner(
            company_id=cid,
            name=name or f"Costing Partner {uuid.uuid4().hex[:8]}",
            partner_type=PartnerType.company,
            is_customer=True,
        )
        db.add(partner)
        db.commit()
        db.refresh(partner)
        return partner

    return _make


# ── Catalogue: Cost Types / Phases / Tasks / Direct Costs / PK lists ───────


@pytest.fixture
def standard_cost_type(db, seeded_pt_costing_config):
    """A non-PK Study Type of this test module's own (distinct name each
    call's test, since ``uq_cost_type_name`` is per-company)."""
    from api.v1.pt_costing.models import CostType

    ct = CostType(
        company_id=seeded_pt_costing_config.id,
        name=f"Standard Study Type {uuid.uuid4().hex[:8]}",
        is_pk=False,
    )
    db.add(ct)
    db.commit()
    db.refresh(ct)
    return ct


@pytest.fixture(scope="module")
def pk_cost_type(db, seeded_pt_costing_config):
    """The seeded Pharmacokinetics row (``is_pk=True``) — one per company,
    seeded by ``seed_pt_costing_for_company``."""
    from api.v1.pt_costing.models import CostType

    ct = (
        db.query(CostType)
        .filter(
            CostType.company_id == seeded_pt_costing_config.id,
            CostType.is_pk.is_(True),
        )
        .first()
    )
    assert ct is not None, "pt_costing seed should provide a Pharmacokinetics CostType"
    return ct


@pytest.fixture
def make_task_phase(db, seeded_pt_costing_config):
    from api.v1.pt_costing.models import TaskPhase

    def _make(*, name: str | None = None, company=None):
        cid = (company or seeded_pt_costing_config).id
        phase = TaskPhase(company_id=cid, name=name or f"Phase {uuid.uuid4().hex[:8]}")
        db.add(phase)
        db.commit()
        db.refresh(phase)
        return phase

    return _make


@pytest.fixture
def make_cost_task(db, seeded_pt_costing_config):
    from api.v1.pt_costing.models import CostTask

    def _make(
        *,
        phase_id,
        name: str | None = None,
        is_default: bool = True,
        work_code: str | None = None,
        company=None,
    ):
        cid = (company or seeded_pt_costing_config).id
        task = CostTask(
            company_id=cid,
            name=name or f"Task {uuid.uuid4().hex[:8]}",
            phase_id=phase_id,
            is_default=is_default,
            work_code=work_code,
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        return task

    return _make


@pytest.fixture
def make_direct_cost(db, seeded_pt_costing_config):
    from api.v1.pt_costing.models import DirectCost

    def _make(
        *,
        product_id,
        cost_kind,
        cost: Decimal = Decimal("0"),
        is_default: bool = True,
        description: str | None = None,
        company=None,
    ):
        cid = (company or seeded_pt_costing_config).id
        record = DirectCost(
            company_id=cid,
            product_id=product_id,
            cost_kind=cost_kind,
            cost=cost,
            is_default=is_default,
            description=description,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return record

    return _make


@pytest.fixture
def make_pk_model(db, seeded_pt_costing_config):
    from api.v1.pt_costing.models import PkModel

    def _make(*, name: str | None = None, cost: Decimal = Decimal("0"), company=None):
        cid = (company or seeded_pt_costing_config).id
        row = PkModel(
            company_id=cid, name=name or f"PK Model {uuid.uuid4().hex[:8]}", cost=cost
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    return _make


@pytest.fixture
def make_pk_expense(db, seeded_pt_costing_config):
    from api.v1.pt_costing.models import PkExpense

    def _make(*, name: str | None = None, cost: Decimal = Decimal("0"), company=None):
        cid = (company or seeded_pt_costing_config).id
        row = PkExpense(
            company_id=cid, name=name or f"PK Expense {uuid.uuid4().hex[:8]}", cost=cost
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    return _make


@pytest.fixture
def make_pk_sample(db, seeded_pt_costing_config):
    from api.v1.pt_costing.models import PkSample

    def _make(*, name: str | None = None, time: Decimal = Decimal("0"), company=None):
        cid = (company or seeded_pt_costing_config).id
        row = PkSample(
            company_id=cid, name=name or f"PK Sample {uuid.uuid4().hex[:8]}", time=time
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    return _make


@pytest.fixture
def make_pk_production(db, seeded_pt_costing_config):
    from api.v1.pt_costing.models import PkProduction

    def _make(
        *,
        name: str | None = None,
        labor_rate: Decimal = Decimal("0"),
        est_hours: Decimal = Decimal("0"),
        company=None,
    ):
        cid = (company or seeded_pt_costing_config).id
        row = PkProduction(
            company_id=cid,
            name=name or f"PK Production {uuid.uuid4().hex[:8]}",
            labor_rate=labor_rate,
            est_hours=est_hours,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    return _make


# ── Settings ─────────────────────────────────────────────────────────────────


@pytest.fixture
def set_pt_settings(client, pt_manager_headers):
    """``man_hour_rate``/``margin_percentage`` are snapshotted onto a new
    estimate at creation (services.py), so a test that cares about the exact
    total must set Settings *before* creating the estimate."""

    def _set(
        *,
        cost_per_man_hour: Decimal | None = None,
        margin_percentage: Decimal | None = None,
        headers=None,
    ):
        payload = {}
        if cost_per_man_hour is not None:
            payload["cost_per_man_hour"] = str(cost_per_man_hour)
        if margin_percentage is not None:
            payload["margin_percentage"] = str(margin_percentage)
        response = client.put(
            f"{BASE}/settings", headers=headers or pt_manager_headers, json=payload
        )
        assert response.status_code == 200, response.text
        return response.json()

    return _set


# ── A fully built & priced standard estimate ────────────────────────────────

#: Fixed, hand-computable inputs for ``priced_standard_estimate`` — every test
#: using it can recompute the same expected totals from these constants
#: rather than trusting the fixture's own arithmetic.
MAN_HOUR_RATE = Decimal("10.00")
MARGIN_PERCENTAGE = Decimal("5.00")
DIRECT_COST_VALUE = Decimal("25.0000")
DIRECT_LINE_UNITS = 3
TASK_REPEAT = 2
TASK_HOUR_PER_REPEAT = Decimal("4.00")
TASK_NUM_WORKERS = 2

EXPECTED_TOTAL_DIRECTS = DIRECT_COST_VALUE * DIRECT_LINE_UNITS
EXPECTED_TOTAL_LABOUR = (
    MAN_HOUR_RATE * (TASK_REPEAT * TASK_HOUR_PER_REPEAT) * TASK_NUM_WORKERS
)
EXPECTED_SUB_TOTAL = EXPECTED_TOTAL_DIRECTS + EXPECTED_TOTAL_LABOUR
EXPECTED_MARGIN_VALUE = EXPECTED_SUB_TOTAL * MARGIN_PERCENTAGE / 100
EXPECTED_NET_TOTAL_NO_ADJ = EXPECTED_SUB_TOTAL + EXPECTED_MARGIN_VALUE


@pytest.fixture
def priced_standard_estimate(
    client,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
    make_purchasable_product,
    make_partner,
    make_task_phase,
    make_cost_task,
    make_direct_cost,
    set_pt_settings,
):
    """A draft, non-PK estimate: Build Costing already run, its one direct
    line and one task line already primed to the constants above — so
    ``totals`` on the response always equals ``EXPECTED_*``. Built with
    Manager headers (every verb but ``adjust``) so callers that need to lock
    it via a quotation don't also have to reckon with the create/update
    permission split (§test_permissions.py covers that split on its own)."""
    set_pt_settings(
        cost_per_man_hour=MAN_HOUR_RATE, margin_percentage=MARGIN_PERCENTAGE
    )

    quotation_product_id = make_quotation_product()
    direct_product_id = make_purchasable_product(standard_price=DIRECT_COST_VALUE)
    partner = make_partner()
    phase = make_task_phase()
    task = make_cost_task(phase_id=phase.id, is_default=True)
    direct_cost = make_direct_cost(
        product_id=direct_product_id,
        cost_kind="consumable",
        cost=DIRECT_COST_VALUE,
        is_default=True,
    )

    create_resp = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_manager_headers,
        json={
            "cost_type_id": str(standard_cost_type.id),
            "quotation_product_id": str(quotation_product_id),
            "partner_id": str(partner.id),
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    estimate = create_resp.json()

    build_resp = client.post(
        f"{BASE}/cost-estimates/{estimate['id']}/build", headers=pt_manager_headers
    )
    assert build_resp.status_code == 200, build_resp.text
    built = build_resp.json()

    # Match by the catalogue row's own id rather than assuming these are the
    # ONLY item lines on the build — the shared tenant's catalogue
    # accumulates is_default rows across every test in this module, so a
    # fresh build also drags in everyone else's (zero-quantity, so
    # zero-total) lines alongside this fixture's own.
    direct_line = next(
        line
        for line in built["direct_lines"]
        if line["direct_cost_id"] == str(direct_cost.id)
    )
    task_line = next(
        line for line in built["task_lines"] if line["task_id"] == str(task.id)
    )

    patch_direct = client.patch(
        f"{BASE}/cost-estimates/{estimate['id']}/direct-lines/{direct_line['id']}",
        headers=pt_manager_headers,
        json={"units": DIRECT_LINE_UNITS},
    )
    assert patch_direct.status_code == 200, patch_direct.text

    patch_task = client.patch(
        f"{BASE}/cost-estimates/{estimate['id']}/task-lines/{task_line['id']}",
        headers=pt_manager_headers,
        json={
            "repeat": TASK_REPEAT,
            "hour_per_repeat": str(TASK_HOUR_PER_REPEAT),
            "num_of_workers": TASK_NUM_WORKERS,
        },
    )
    assert patch_task.status_code == 200, patch_task.text

    final = client.get(
        f"{BASE}/cost-estimates/{estimate['id']}", headers=pt_manager_headers
    ).json()

    return {
        "estimate": final,
        "direct_line_id": direct_line["id"],
        "task_line_id": task_line["id"],
        "partner": partner,
        "cost_type": standard_cost_type,
        "quotation_product_id": quotation_product_id,
        "direct_product_id": direct_product_id,
    }


# ── A built, priced PK estimate ─────────────────────────────────────────────

PK_MODEL_COST_PER_ANIMAL = Decimal("100")
PK_MODEL_NUM_ANIMALS = 2
PK_MODEL_NUM_SPARES = 1
PK_EXPENSE_UNIT_COST = Decimal("20")
PK_EXPENSE_UNITS = 5
PK_SAMPLE_NUM_SAMPLES = 4
PK_SAMPLE_TIME_PER_SAMPLE = Decimal("1.5")
PK_PRODUCTION_EST_HOURS = Decimal("8")
PK_PRODUCTION_LABOR_RATE = Decimal("12")
PK_MAN_HOUR_RATE = Decimal("10.00")

EXPECTED_PK_MODEL_SUB_TOTAL = PK_MODEL_COST_PER_ANIMAL * (
    PK_MODEL_NUM_ANIMALS + PK_MODEL_NUM_SPARES
)
EXPECTED_PK_EXPENSE_SUB_TOTAL = PK_EXPENSE_UNIT_COST * PK_EXPENSE_UNITS
EXPECTED_PK_SAMPLE_SUBTOTAL_SAMPLE = PK_SAMPLE_NUM_SAMPLES * PK_SAMPLE_TIME_PER_SAMPLE
EXPECTED_PK_SAMPLE_SUB_TOTAL = EXPECTED_PK_SAMPLE_SUBTOTAL_SAMPLE * PK_MAN_HOUR_RATE
EXPECTED_PK_PRODUCTION_SUB_TOTAL = PK_PRODUCTION_EST_HOURS * PK_PRODUCTION_LABOR_RATE
EXPECTED_PK_STUDY_SUBTOTAL = (
    EXPECTED_PK_MODEL_SUB_TOTAL
    + EXPECTED_PK_EXPENSE_SUB_TOTAL
    + EXPECTED_PK_SAMPLE_SUB_TOTAL
    + EXPECTED_PK_PRODUCTION_SUB_TOTAL
)


@pytest.fixture
def make_priced_pk_estimate(
    client,
    pt_manager_headers,
    pk_cost_type,
    make_quotation_product,
    make_partner,
    make_pk_model,
    make_pk_expense,
    make_pk_sample,
    make_pk_production,
    set_pt_settings,
):
    """Factory: a built PK estimate with one of each of the four PK line
    tables, at the fixed ``EXPECTED_PK_*`` values above. ``profit_margin``/
    ``pk`` are left unset unless passed — ``study_total_cost`` then varies
    with the caller's own choice there, so it is left for the test to
    compute rather than asserted here."""

    def _make(
        *,
        profit_margin: Decimal | None = None,
        pk_amount: Decimal | None = None,
        headers=None,
    ):
        headers = headers or pt_manager_headers
        set_pt_settings(cost_per_man_hour=PK_MAN_HOUR_RATE, headers=headers)

        quotation_product_id = make_quotation_product()
        partner = make_partner()
        model = make_pk_model()
        expense = make_pk_expense()
        sample = make_pk_sample()
        production = make_pk_production()

        create_resp = client.post(
            f"{BASE}/cost-estimates",
            headers=headers,
            json={
                "cost_type_id": str(pk_cost_type.id),
                "quotation_product_id": str(quotation_product_id),
                "partner_id": str(partner.id),
            },
        )
        assert create_resp.status_code == 201, create_resp.text
        estimate = create_resp.json()
        eid = estimate["id"]

        build_resp = client.post(f"{BASE}/cost-estimates/{eid}/build", headers=headers)
        assert build_resp.status_code == 200, build_resp.text
        assert build_resp.json()["is_generated"] is True
        assert build_resp.json()["direct_lines"] == []
        assert build_resp.json()["task_lines"] == []

        for path, payload in (
            (
                "pk-model-lines",
                {
                    "model_id": str(model.id),
                    "cost_per_animal": str(PK_MODEL_COST_PER_ANIMAL),
                    "num_animals": PK_MODEL_NUM_ANIMALS,
                    "num_spares": PK_MODEL_NUM_SPARES,
                },
            ),
            (
                "pk-expense-lines",
                {
                    "expense_id": str(expense.id),
                    "unit_cost": str(PK_EXPENSE_UNIT_COST),
                    "units": PK_EXPENSE_UNITS,
                },
            ),
            (
                "pk-sample-lines",
                {
                    "sample_id": str(sample.id),
                    "num_samples": PK_SAMPLE_NUM_SAMPLES,
                    "time_per_sample": str(PK_SAMPLE_TIME_PER_SAMPLE),
                },
            ),
            (
                "pk-production-lines",
                {
                    "production_id": str(production.id),
                    "est_hours": str(PK_PRODUCTION_EST_HOURS),
                    "labor_rate": str(PK_PRODUCTION_LABOR_RATE),
                },
            ),
        ):
            resp = client.post(
                f"{BASE}/cost-estimates/{eid}/{path}", headers=headers, json=payload
            )
            assert resp.status_code == 201, resp.text

        patch_payload = {}
        if profit_margin is not None:
            patch_payload["profit_margin"] = str(profit_margin)
        if pk_amount is not None:
            patch_payload["pk"] = str(pk_amount)
        if patch_payload:
            patch_resp = client.patch(
                f"{BASE}/cost-estimates/{eid}", headers=headers, json=patch_payload
            )
            assert patch_resp.status_code == 200, patch_resp.text

        final = client.get(f"{BASE}/cost-estimates/{eid}", headers=headers).json()
        return {
            "estimate": final,
            "partner": partner,
            "quotation_product_id": quotation_product_id,
        }

    return _make
