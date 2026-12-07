"""Export the OpenAPI document to docs/openapi.json (no database connection is opened)."""
from __future__ import annotations

import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://demo:demo@127.0.0.1:5432/demo")

from app.main import create_app  # noqa: E402


def main() -> None:
    spec = create_app().openapi()
    target = ROOT / "docs" / "openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {target} ({target.stat().st_size} bytes, {len(spec['paths'])} paths)")


if __name__ == "__main__":
    main()
