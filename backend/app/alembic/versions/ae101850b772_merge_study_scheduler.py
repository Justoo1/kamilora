"""placeholder for the removed Study Scheduler merge point (no DDL)

`ae101850b772` used to merge the Study Scheduler walkthrough's head
(`c8e1a5f3d726`) with `f3a5c7e9b1d4`. #549 (dc57829b) removed the walkthrough
and its sixteen migrations from develop, this merge included, but by then:

  - `main` had shipped them (staging and production US ran them), and
  - `c7e2a9d4b6f1` (substance tracker study number) had been written on top
    of this revision, so develop no longer built a revision map at all
    (KeyError: 'ae101850b772').

Brought back with `f3a5c7e9b1d4` as its only parent, so every database's
history still resolves:

  - a database that ran `main` sits at `c7e2a9d4b6f1`; its ancestry is this
    revision and `f3a5c7e9b1d4`, so `upgrade head` still runs the Facility
    study planner chain (`4d77fd817d0b` .. `d8e3f5a1b692`) and the merge
    `b9d4e6f8a1c3`. Its ss_/ss2_ tables stay where they are: nothing creates
    or reads them now, and dropping them is a separate decision.
  - a database at `d8e3f5a1b692` runs this (nothing), `c7e2a9d4b6f1`, then
    the merge.
  - a fresh database never creates an ss_ table.

Not repointing `c7e2a9d4b6f1.down_revision` instead: databases that ran
`main` already record it as applied, so a new parent would make them skip
the planner chain.

A database stopped at one of the removed scheduler revisions (not `ae1018`
or `c7e2`) still cannot upgrade; stamp it to `f3a5c7e9b1d4` first.

Revision ID: ae101850b772
Revises: f3a5c7e9b1d4
Create Date: 2026-11-27 10:22:04.574810
"""

from collections.abc import Sequence

revision: str = "ae101850b772"
down_revision: str | Sequence[str] | None = "f3a5c7e9b1d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
