#!/usr/bin/env python3
"""Fill ${NAME} and ${NAME:-default} in a template from the environment.

Fails, naming every variable, if any ${NAME} without a default is unset or
empty: a node must never start on a half-filled config.
"""
import os
import re
import sys

PATTERN = re.compile(r"\$\{([A-Z][A-Z0-9_]*)(?::-([^}]*))?\}")


def main() -> int:
    text = open(sys.argv[1], encoding="utf-8").read()
    missing: list[str] = []

    def fill(m: re.Match) -> str:
        name, default = m.group(1), m.group(2)
        value = os.environ.get(name, "")
        if value:
            return value
        if default is not None:
            return default
        missing.append(name)
        return ""

    out = PATTERN.sub(fill, text)
    if missing:
        print("patroni config: these must be set: " + ", ".join(sorted(set(missing))), file=sys.stderr)
        return 1
    sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
