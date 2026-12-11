import uuid

import pytest


@pytest.fixture
def isolated_company(db):
    """Create a fresh Company so seeding/exception counts are deterministic."""
    from api.v1.company.models import Company

    company = Company(
        id=uuid.uuid4(), company_name=f"TitleCase Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def test_title_case_basic(db, isolated_company):
    from api.v1.sop_tracker.services.title_case import title_case_for_company

    result = title_case_for_company(
        db, "clinical sample handling sop", isolated_company.id
    )
    assert result == "Clinical Sample Handling SOP"


def test_title_case_exception_list(db, isolated_company):
    from api.v1.sop_tracker.services.title_case import title_case_for_company

    result = title_case_for_company(
        db, "standard operating procedure for the lab", isolated_company.id
    )
    assert result == "Standard Operating Procedure for the Lab"


def test_title_case_first_word_always_capitalised(db, isolated_company):
    from api.v1.sop_tracker.services.title_case import title_case_for_company

    result = title_case_for_company(db, "the protocol", isolated_company.id)
    assert result == "The Protocol"


def test_title_case_seeds_defaults_on_first_call(db, isolated_company):
    from api.v1.sop_tracker.models import WordException
    from api.v1.sop_tracker.services.title_case import title_case_for_company

    pre_count = (
        db.query(WordException)
        .filter(WordException.company_id == isolated_company.id)
        .count()
    )
    assert pre_count == 0

    title_case_for_company(db, "anything", isolated_company.id)

    post_count = (
        db.query(WordException)
        .filter(WordException.company_id == isolated_company.id)
        .count()
    )
    assert post_count == 12


def test_title_case_respects_custom_exception(db, isolated_company):
    from api.v1.sop_tracker.schemas import WordExceptionCreate
    from api.v1.sop_tracker.services.title_case import title_case_for_company
    from api.v1.sop_tracker.services.word_exceptions import create_word_exception

    create_word_exception(
        db,
        payload=WordExceptionCreate(word="via"),
        company_id=isolated_company.id,
    )

    result = title_case_for_company(db, "delivered via courier", isolated_company.id)
    assert result == "Delivered via Courier"
