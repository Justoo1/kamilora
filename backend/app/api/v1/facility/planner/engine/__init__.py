"""Facility study planner engine: design → study model → dated tasks.

Alf Botchway's Study Scheduler "v2 engine" (lab-scheduling hand-over of 2026-11-27),
kept as close to his copy as formatting allows so later versions can be diffed in.

Pure Python, no Kamilora imports, so it is tested on its own:

* ``blocks``     - .docx / sales-order HTML / text → canonical HTML → paragraphs and table grids
* ``grouptable`` - the group table: groups, cohorts × sex counts, dose, route, per-group columns
* ``sections``   - "HEADING: text" sections, captions, footnotes
* ``library``    - the procedure library (data: names, synonyms, default timing, skill, room, minutes)
* ``timing``     - timing phrases → rules; ``selectors`` - "3/sex/group of TK animals" → who
* ``reader``     - all of the above → ``model.StudyModel`` with questions for anything assumed
* ``checks``     - the design's stated totals vs what was read (animals, samples)
* ``expand``     - model → occurrences (study days) → dated tasks
* ``describe``   - plain-English rules and a JSON view for review pages

See docs/FACILITY_STUDY_PLANNER_DESIGN.md.
"""
