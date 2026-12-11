from uuid import uuid4

from api.v1.partners.filters import PartnerFilter, PartnerSortField
from api.v1.partners.models import PartnerType


def test_filter_defaults():
    f = PartnerFilter()
    assert f.type is None
    assert f.is_customer is None
    assert f.is_vendor is None
    assert f.is_active is None
    assert f.country is None
    assert f.tag_id is None
    assert f.q is None
    assert f.sort == PartnerSortField.name_asc


def test_filter_accepts_all_fields():
    tid = uuid4()
    f = PartnerFilter(
        type=PartnerType.company,
        is_customer=True,
        is_vendor=False,
        is_active=False,
        country="USA",
        tag_id=tid,
        q="acme",
        sort=PartnerSortField.created_at_desc,
    )
    assert f.type == PartnerType.company
    assert f.is_customer is True
    assert f.is_vendor is False
    assert f.is_active is False
    assert f.country == "USA"
    assert f.tag_id == tid
    assert f.q == "acme"
    assert f.sort == PartnerSortField.created_at_desc
