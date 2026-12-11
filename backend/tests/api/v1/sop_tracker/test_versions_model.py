"""DB-level invariant tests for the SopVersion model (SOP-200a).

These tests exercise the ORM/schema directly — no HTTP layer — to confirm
NOT NULL constraints, server-side defaults, and the PG enum default for the
state machine. CRUD endpoints land in SOP-202a.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import doc_type_sequence_id


def _make_document(db, seeded_company):
    """Create a DocumentType + Document + owner User and return them.

    Versions need (company_id, document_id, owner_id) at minimum to insert.
    """
    from api.v1.sop_tracker.models import Document, DocumentType
    from api.v1.users.models import User
    from core.security import hash_password

    suffix = uuid.uuid4().hex[:8]

    owner = User(
        id=uuid.uuid4(),
        email=f"sop_ver_owner_{suffix}@test.com",
        # hash_password is mandatory — see partners-context.md §12
        # (literal passwords corrupt the session-scoped test DB and
        # later crash auth tests with passlib.exc.UnknownHashError).
        password=hash_password("test-password"),
    )
    db.add(owner)
    db.flush()

    doc_type = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"VerType {suffix}",
        code_prefix=f"VT-{suffix}",
        excluded_index=True,
        is_internal=False,
        last_type_count=0,
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"VT-{suffix}"),
    )
    db.add(doc_type)
    db.flush()

    document = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"VerDoc {suffix}",
        type_id=doc_type.id,
        owner_id=owner.id,
        type_count=1,
        can_modify=True,
        active=True,
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    db.refresh(owner)
    return document, owner


def test_company_id_not_null(db, seeded_company):
    """Inserting a SopVersion without company_id must raise IntegrityError."""
    from api.v1.sop_tracker.models import SopVersion

    document, owner = _make_document(db, seeded_company)

    version = SopVersion(
        document_id=document.id,
        owner_id=owner.id,
    )
    db.add(version)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_state_default_is_draft(db, seeded_company):
    """Omitting state on insert should yield SopVersionState.draft."""
    from api.v1.sop_tracker.models import SopVersion, SopVersionState

    document, owner = _make_document(db, seeded_company)

    version = SopVersion(
        company_id=seeded_company.id,
        document_id=document.id,
        owner_id=owner.id,
    )
    db.add(version)
    db.commit()
    db.refresh(version)

    assert version.state == SopVersionState.draft


def test_required_fields_default(db, seeded_company):
    """Fresh row with only mandatory FKs set should inherit the documented defaults."""
    from api.v1.sop_tracker.models import SopVersion, SopVersionDuration

    document, owner = _make_document(db, seeded_company)

    version = SopVersion(
        company_id=seeded_company.id,
        document_id=document.id,
        owner_id=owner.id,
    )
    db.add(version)
    db.commit()
    db.refresh(version)

    assert version.revision_count == 0
    assert version.rev_number == 0
    assert version.is_effective is False
    assert version.is_rejected is False
    assert version.is_master_reject is True
    assert version.duration == SopVersionDuration.new
    assert version.can_edit is True
    assert version.locked is False


def _make_version(db, seeded_company):
    """Create a Document + SopVersion + owner and return (version, owner)."""
    from api.v1.sop_tracker.models import SopVersion

    document, owner = _make_document(db, seeded_company)
    version = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=document.id,
        owner_id=owner.id,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return version, owner


def test_signature_unique_per_version_kind(db, seeded_company):
    """UNIQUE(version_id, kind) — second submitter on same version fails;
    a different kind on the same version succeeds."""
    from api.v1.sop_tracker.models import Signature, SignatureKind

    version, owner = _make_version(db, seeded_company)

    sig1 = Signature(
        company_id=seeded_company.id,
        version_id=version.id,
        kind=SignatureKind.submitter,
        image_base64="data:image/png;base64,AAAA",
        signed_by_user_id=owner.id,
    )
    db.add(sig1)
    db.commit()

    sig_dup = Signature(
        company_id=seeded_company.id,
        version_id=version.id,
        kind=SignatureKind.submitter,
        image_base64="data:image/png;base64,BBBB",
        signed_by_user_id=owner.id,
    )
    db.add(sig_dup)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    sig_other = Signature(
        company_id=seeded_company.id,
        version_id=version.id,
        kind=SignatureKind.approver,
        image_base64="data:image/png;base64,CCCC",
        signed_by_user_id=owner.id,
    )
    db.add(sig_other)
    db.commit()
    db.refresh(sig_other)
    assert sig_other.kind == SignatureKind.approver


def test_signature_company_id_not_null(db, seeded_company):
    """Inserting a Signature without company_id must raise IntegrityError."""
    from api.v1.sop_tracker.models import Signature, SignatureKind

    version, owner = _make_version(db, seeded_company)

    sig = Signature(
        version_id=version.id,
        kind=SignatureKind.submitter,
        image_base64="data:image/png;base64,AAAA",
        signed_by_user_id=owner.id,
    )
    db.add(sig)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
