"""``search_documents`` — answer from SOPs and Document Library files, with
citations.

Full-text search over the passage index (``..doc_index``), then a per-record
access check for THIS reader (``..record_threads.can_open``: the record's own
read verbs and its ``visible_to`` rule — SOP visibility, library folder
access), so a passage from a document the user cannot open is never returned
or even counted. Each Document Library document quoted is logged in its
access log as ``ai_read``.

The model is told to answer only from the returned passages and to cite each
point as a link to the document, ``[KG:041:02 · Safety](/sop-tracker/…)``,
which the chat renders as a link.
"""

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..tool_context import ToolContext
from .registry import tool

CANDIDATES = 80
MAX_PER_DOCUMENT = 3
PASSAGE_CHARS = 1200


class SearchDocumentsParams(BaseModel):
    q: str = Field(
        min_length=2,
        max_length=300,
        description="What to look for, in the words a procedure would use "
        "(e.g. 'gowning before entering the barrier').",
    )
    source: Literal["sop", "document_library"] | None = Field(
        default=None, description="Only SOPs, or only Document Library files."
    )
    limit: int = Field(default=6, ge=1, le=12)


def _readable_any(ctx: ToolContext) -> bool:
    """Shown to users who can read SOPs or the Document Library at all."""
    from ..tool_context import ToolPermissionError, check_tool_permission

    for app, verbs in (
        ("sop_tracker", ("read", "read_external", "read_internal_only")),
        ("document_library", ("read",)),
    ):
        for verb in verbs:
            try:
                check_tool_permission(ctx, app, [verb])
                return True
            except ToolPermissionError:
                continue
    return False


@tool(
    name="search_documents",
    description=(
        "Search the text of effective SOPs and Document Library files for "
        "passages that answer a question ('how do we gown for the barrier "
        "room?'). Returns passages with a reference, section and link. Answer "
        "only from them and cite each point as a markdown link "
        "[reference · section](link)."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
    always_exposed=True,
    visible=_readable_any,
)
def search_documents(db: Session, params: SearchDocumentsParams, *, ctx: ToolContext):
    from ..doc_index import log_library_reads
    from ..models import AIDocChunk
    from ..record_threads import can_open

    query = func.websearch_to_tsquery("english", params.q)
    rows_query = db.query(AIDocChunk).filter(
        AIDocChunk.company_id == ctx.company_id, AIDocChunk.search.op("@@")(query)
    )
    if params.source:
        rows_query = rows_query.filter(AIDocChunk.source == params.source)
    candidates = (
        rows_query.order_by(func.ts_rank_cd(AIDocChunk.search, query).desc())
        .limit(CANDIDATES)
        .all()
    )

    allowed: dict[tuple[str, object], bool] = {}
    per_document: dict[object, int] = {}
    chosen = []
    for row in candidates:
        key = (row.res_model, row.res_id)
        if key not in allowed:
            allowed[key] = can_open(db, ctx, row.res_model, row.res_id)
        if not allowed[key] or per_document.get(row.res_id, 0) >= MAX_PER_DOCUMENT:
            continue
        per_document[row.res_id] = per_document.get(row.res_id, 0) + 1
        chosen.append(row)
        if len(chosen) >= params.limit:
            break

    log_library_reads(db, ctx, chosen)
    passages = [
        {
            "reference": row.reference,
            "title": row.title,
            "section": row.section,
            "link": row.link,
            "kind": "SOP" if row.source == "sop" else "Document Library",
            "text": row.content[:PASSAGE_CHARS]
            or "(No readable text — it may be a scanned image. Open it to read it.)",
        }
        for row in chosen
    ]
    if not passages and not candidates:
        indexed = (
            db.query(AIDocChunk.id)
            .filter(AIDocChunk.company_id == ctx.company_id)
            .first()
        )
        if indexed is None:
            return {
                "query": params.q,
                "passages": [],
                "note": (
                    "The document index is still being built, so nothing can be "
                    "searched yet. Tell the user to try again later — do not say "
                    "the documents don't exist."
                ),
            }
    if not passages:
        return {
            "query": params.q,
            "passages": [],
            "note": (
                "Nothing in the SOPs or documents this user can open matches. "
                "Say so plainly; do not answer from general knowledge as if it "
                "were the company's procedure. Suggest other words to try."
            ),
        }
    return {
        "query": params.q,
        "passages": passages,
        "note": (
            "Answer ONLY from these passages. Cite each point as a markdown link "
            "[reference · section](link). If they do not answer the question, "
            "say so. Quote procedure steps exactly; never fill gaps from "
            "general knowledge."
        ),
    }
