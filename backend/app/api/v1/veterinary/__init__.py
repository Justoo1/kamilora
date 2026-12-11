"""Veterinary Care.

Ported from the Odoo `veterinary_care` addon (one model, `veterinary.care.task`:
a care request moving draft → submitted → in progress → completed) and grown
into the clinical record a GLP vivarium keeps: SOAP exam notes, treatment
plans with a dose administration record, cage-side sick-animal reports, daily
room health rounds and humane-endpoint scoring. See
`docs/VETERINARY_PORT_SPEC.md`.

Dependency direction: this module imports from `test_management` (animals,
cages, weights, the animal's own treatment history), `facility` (rooms),
`study_radar` (study + Study Director), `substance_tracker` (veterinary
medicines), `calendar`, `chatter` and `sequences`. Nothing imports from here.
"""

# AI Assistant auto-catalog hints (see ai_assistant/tools/catalog.py). Hints
# can only narrow what the assistant may reach, never widen it.
AI_HINTS = {
    "label": "Veterinary Care",
    "aliases": [
        "veterinary",
        "vet",
        "vet care",
        "care request",
        "sick animal",
        "treatment",
        "health round",
        "humane endpoint",
    ],
    "entities": {
        "cases": {"reference_prefix": ["VET"]},
    },
}
