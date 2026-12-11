"""Record types whose files moved elsewhere.

A module whose records now keep their files somewhere else (QADM → the
Document Library) registers here. For those record types the Attachments
API takes no new file and deletes none: the rows already attached stay
exactly as they were — readable and downloadable, as a record of what was
attached — while new files go where the message says.

The owning module registers (one-way, like Chatter's registry); nothing
here imports it.
"""

MOVED: dict[str, str] = {}


def register_moved(res_model: str, message: str) -> None:
    MOVED[res_model] = message


def moved_message(res_model: str) -> str | None:
    return MOVED.get(res_model)
