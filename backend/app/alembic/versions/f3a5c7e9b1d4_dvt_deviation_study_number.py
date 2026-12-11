"""deviation_tracker — a deviation keeps its study's number

Revision ID: f3a5c7e9b1d4
Revises: e8b0c2d4f6a9
Create Date: 2026-11-26 17:00:00.000000

`dvt_deviation.study_number`: the number of the study a deviation is against,
so one raised before its study reaches Study Radar can name it, and be linked
to it once it does (`services/study_links.py`, nightly and on demand).

Existing rows:

* linked to a study: the study's own number;
* not linked, but imported from Odoo naming a study not held here: the
  importer wrote that number into Additional Information as "Study (as
  recorded in <legacy system name>, not in Study Radar yet): <number>". The
  number moves to the new field, the line leaves Additional Information, and
  the deviation's history says so (a system entry, as the import's own are).

The link itself is left to the linking job: run `make prod-dvt-link-studies
r=<region> apply=true` after this, or wait for the night.
"""

import re
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a5c7e9b1d4"
down_revision: str | Sequence[str] | None = "e8b0c2d4f6a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Every wording the importer has used for the line (whatever it named the
#: old system).
STUDY_LINE = re.compile(
    r"^Study \(as recorded in [^,\n]+, not in Study Radar yet\): *(?P<number>[^\n]*?) *$\n?",
    re.MULTILINE,
)


def _without_line(text: str) -> str | None:
    rest = STUDY_LINE.sub("", text, count=1)
    rest = re.sub(r"\n{3,}", "\n\n", rest).strip()
    return rest or None


def upgrade() -> None:
    op.add_column(
        "dvt_deviation", sa.Column("study_number", sa.String(64), nullable=True)
    )
    op.execute(
        """
        UPDATE dvt_deviation d
        SET study_number = s.study_number
        FROM sr_study s
        WHERE s.id = d.study_id AND s.study_number IS NOT NULL
        """
    )

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            """
            SELECT id, company_id, deviation_number, additional_information
            FROM dvt_deviation
            WHERE study_id IS NULL
              AND additional_information LIKE '%not in Study Radar yet):%'
            """
        )
    ).fetchall()
    for row in rows:
        match = STUDY_LINE.search(row.additional_information)
        if match is None or not match.group("number").strip():
            continue
        number = match.group("number").strip()[:64]
        bind.execute(
            sa.text(
                """
                UPDATE dvt_deviation
                SET study_number = :number, additional_information = :info
                WHERE id = :id
                """
            ),
            {
                "number": number,
                "info": _without_line(row.additional_information),
                "id": row.id,
            },
        )
        bind.execute(
            sa.text(
                """
                INSERT INTO chatter_messages
                  (id, company_id, res_model, res_id, author_id, message_type,
                   body, is_internal, is_system)
                VALUES
                  (:id, :company_id, 'dvt_deviation', :res_id, NULL, 'note',
                   :body, true, true)
                """
            ),
            {
                "id": uuid.uuid4(),
                "company_id": row.company_id,
                "res_id": row.id,
                "body": (
                    f"Study Number {number} moved from Additional Information "
                    "to its own field; the deviation links to the study once "
                    "it is in Study Radar."
                ),
            },
        )


def downgrade() -> None:
    # The numbers of studies still not linked go back where the import put
    # them, so nothing is lost; the history entries stay (they are history).
    op.execute(
        """
        UPDATE dvt_deviation
        SET additional_information = concat_ws(
          E'\\n\\n', additional_information,
          'Study (as recorded in the legacy system, not in Study Radar yet): ' || study_number)
        WHERE study_id IS NULL AND study_number IS NOT NULL
        """
    )
    op.drop_column("dvt_deviation", "study_number")
