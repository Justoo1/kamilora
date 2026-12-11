from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .models import TemplateEntity

# ── Templates ─────────────────────────────────────────────────────────────


class RecordOption(BaseModel):
    """A study or a deviation as the record pickers show it."""

    id: UUID
    label: str
    detail: str | None = None


class TemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    entity: TemplateEntity
    discriminator: str
    discriminator_label: str
    name: str
    file_name: str
    size_bytes: int
    sha256: str
    tags: list[str]
    unknown_tags: list[str]
    invalid_tags: list[str]
    #: {tag: key}, or {tag: ""} to print nothing — the Variables panel's answers.
    tag_map: dict[str, str] = {}
    #: Open tags the map does not answer (a template saved before mapping).
    unresolved_tags: list[str] = []
    sample_record_id: UUID | None = None
    #: Filled on a single template, not on the list.
    sample_record: RecordOption | None = None
    #: Matching tag → its field, as the file check gives it; single template only.
    known_fields: dict[str, dict[str, str]] = {}
    uploaded_by_name: str | None
    uploaded_at: datetime
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TagCheckResponse(BaseModel):
    """What a file asks for, against what the export gives — before saving."""

    entity: TemplateEntity
    discriminator: str
    discriminator_label: str
    file_name: str
    size_bytes: int
    tags: list[str]
    known: list[str]
    unknown: list[str]
    invalid: list[str]
    #: Names looped over: mapped only to a list.
    loop_sources: list[str] = []
    #: {open tag: the field it most likely means}, preselected on the panel.
    suggestions: dict[str, str] = {}
    #: {open tag: the text around its first use in the file}, so the person
    #: mapping it sees the sentence it sits in.
    snippets: dict[str, str] = {}
    #: {matching tag: {"key", "label"}} — the field each one shows, numbered
    #: fields included; words a list fills for each item are left out.
    known_fields: dict[str, dict[str, str]] = {}
    ok: bool


class FieldInfo(BaseModel):
    key: str
    label: str
    #: text, rich, image, list or numbered
    kind: str


class SampleValuesResponse(BaseModel):
    """What each field of a document prints for one record."""

    record: RecordOption | None
    values: dict[str, str]


class DiscriminatorInfo(BaseModel):
    entity: TemplateEntity
    code: str
    label: str
    keys: list[str]
    patterns: list[str]
    html_keys: list[str]
    image_keys: list[str]
    list_keys: list[str]
    note: str
    #: What a variable can be mapped to, by label.
    fields: list[FieldInfo] = []


class ContractResponse(BaseModel):
    discriminators: list[DiscriminatorInfo]


class BulkIdsRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1)


class SkippedRow(BaseModel):
    id: UUID
    reason: str


class BulkActionResponse(BaseModel):
    done: int
    skipped: list[SkippedRow]


# ── Lookups and export summaries ──────────────────────────────────────────


class StudyOption(BaseModel):
    id: UUID
    study_number: str | None
    title: str


class DeviationOption(BaseModel):
    id: UUID
    deviation_number: str
    state: str
    classification: str | None
    secondary_classification: str | None
    #: The template binding this deviation would use, or null while it is
    #: unclassified and cannot be exported yet.
    discriminator: str | None
    label: str | None


class TemplateState(BaseModel):
    discriminator: str
    label: str
    uploaded: bool
    #: Uploaded, and every variable matched or mapped.
    ready: bool = False
    #: Ready, and this study is the template's Record: the study page shows
    #: this document's export button.
    on_record: bool = False


class StudyExportSummary(BaseModel):
    """Enough for the Exports page to say what each button will produce — or
    why it would produce an empty document."""

    study_id: UUID
    study_number: str | None
    title: str
    sponsor_name: str | None
    order_number: str | None
    approved_change_orders: int
    draft_change_orders: int
    test_articles: int
    reagents: int
    templates: list[TemplateState]


class SignatureState(BaseModel):
    meaning: str
    label: str
    signed: bool
    signed_at: datetime | None
    signer_name: str | None
    has_image: bool


class DeviationExportSummary(BaseModel):
    deviation_id: UUID
    deviation_number: str
    state: str
    discriminator: str | None
    label: str | None
    template_uploaded: bool
    #: Uploaded, and every variable matched or mapped.
    template_ready: bool = False
    #: Ready, and this deviation is the template's Record: the deviation page
    #: shows "Export Deviation To Word".
    template_on_record: bool = False
    signatures: list[SignatureState]


class ChangeOrderExportParams(BaseModel):
    msa_date: date | None = None
