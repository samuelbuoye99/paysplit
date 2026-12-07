"""Write docs/openapi.json from the live application.

The spec is a deliverable, so it must never drift from the code. Run this
after changing any route or schema; CI checks that the committed file matches.

    python scripts/export_openapi.py          # write the file
    python scripts/export_openapi.py --check  # fail if it is out of date
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./.openapi-export.db")

from app.main import app  # noqa: E402

TARGET = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "docs",
    "openapi.json",
)


def main() -> int:
    spec = app.openapi()
    rendered = json.dumps(spec, indent=2, sort_keys=False) + "\n"

    if "--check" in sys.argv:
        try:
            with open(TARGET) as handle:
                current = handle.read()
        except FileNotFoundError:
            current = ""

        if current != rendered:
            print("docs/openapi.json is out of date: run scripts/export_openapi.py")
            return 1

        print("docs/openapi.json is up to date")
        return 0

    with open(TARGET, "w") as handle:
        handle.write(rendered)

    print(f"wrote {TARGET} ({len(spec['paths'])} paths, "
          f"{sum(len(v) for v in spec['paths'].values())} operations)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
