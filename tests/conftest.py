import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def load(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def raw(name: str, leading_ws: int = 0) -> str:
    """Fixture serialized as the live API sends it (optionally with leading whitespace)."""
    return "\r\n \t" * (leading_ws // 4) + json.dumps(load(name))
