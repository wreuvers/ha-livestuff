"""Repository metadata validity and Python syntax checks."""

import ast
import json
import pathlib

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
COMP = ROOT / "custom_components" / "livestuff"


def test_hacs_json():
    d = json.loads((ROOT / "hacs.json").read_text())
    assert d == {"name": "LiveStuff", "render_readme": True, "homeassistant": "2024.6.0"}


def test_manifest():
    d = json.loads((COMP / "manifest.json").read_text())
    assert d["domain"] == "livestuff"
    assert d["name"] == "LiveStuff"
    assert d["version"] == "0.1.0"
    assert d["config_flow"] is True
    assert d["iot_class"] == "cloud_polling"
    assert d["requirements"] == []
    assert d["codeowners"] == ["@wreuvers"]
    assert d["documentation"] == "https://github.com/wreuvers/ha-livestuff"


def test_strings_and_translations():
    s = json.loads((COMP / "strings.json").read_text())
    t = json.loads((COMP / "translations" / "en.json").read_text())
    assert s == t
    assert set(s["config"]["step"]) == {"user", "cloud"}
    assert {"set_field", "refresh"} <= set(s["services"])


def test_services_yaml():
    d = yaml.safe_load((COMP / "services.yaml").read_text())
    assert {"set_field", "refresh"} <= set(d)
    assert {"field", "value"} <= set(d["set_field"]["fields"])


def test_license_and_readme():
    assert "MIT License" in (ROOT / "LICENSE").read_text()
    readme = (ROOT / "README.md").read_text()
    for needle in ("HACS", "livestuff.set_field", "livestuff.refresh", "active_item"):
        assert needle in readme


def test_python_syntax_all_files():
    files = sorted(COMP.rglob("*.py"))
    assert len(files) >= 8
    for f in files:
        ast.parse(f.read_text(), filename=str(f))
