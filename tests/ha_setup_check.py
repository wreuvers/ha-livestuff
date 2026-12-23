"""End-to-end check: set up the integration in a real (in-process) Home Assistant with a mocked API.

Run: .venv-ha/bin/python tests/ha_setup_check.py   (read-only; uses fixtures, no network)
"""

import asyncio
import json
import pathlib
import sys
import tempfile

from aioresponses import aioresponses

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from conftest import load  # noqa: E402

from homeassistant import config_entries, loader  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.setup import async_setup_component  # noqa: E402

B = "https://api.livestuff.com"
WS = "\r\n   \t\r\n"


def mock_api(m, repeat=True):
    m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers={"Set-Cookie": "LSSID=x; Path=/"}, repeat=True)
    m.get(f"{B}/wreuvers/GetClouds.json", body=WS + json.dumps(load("user_getclouds")), repeat=True)
    m.get(f"{B}/wreuvers/NavigationClouds/GetItems.json", body=json.dumps({"Results": [], "Available_Pages": 1}), repeat=True)
    m.get(f"{B}/wreuvers/Generators/GetItems.json", body=json.dumps(load("generators_getitems")), repeat=True)
    import re
    m.get(re.compile(rf"{B}/wreuvers/Generators/GetItems\.json\?Fields=.*"), body=json.dumps(load("generators_getitems_fields")), repeat=True)
    for key, dri in [
        ("westinghousewgen9500df", "WestinghouseWGen9500DF"),
        ("hondaeu3200igenerator", "HondaEU3200iGenerator"),
        ("generacguardianultrasource17500", "GeneracGuardianUltraSource17500"),
        ("westinghousewgen75007500wattportablegenerator", "WestinghouseWGen75007500WattPortableGenerator"),
    ]:
        m.get(f"{B}/wreuvers/Generators/{dri}/GetClouds.json", body=WS + json.dumps(load(f"{key}_getclouds")), repeat=True)
        m.get(re.compile(rf"{B}/wreuvers/Generators/{dri}/MaintenanceSchedule/GetItems\.json.*"), body=json.dumps(load(f"{key}_ms_getitems_fields")), repeat=True)
        clouds = load(f"{key}_getclouds")["Results"]
        for c in clouds:
            from custom_components.livestuff.api import normalize_dri
            cd = normalize_dri(c["DRI"])
            if not cd.endswith("MaintenanceSchedule"):
                m.get(re.compile(rf"{B}{re.escape(cd)}/GetItems\.json.*"), body=json.dumps({"Results": [], "Available_Pages": 0}), repeat=True)
    # single field checks: default unset for numeric 0 fields
    m.get(re.compile(rf"{B}/.*/GetFieldValue\.json\?Field=.*"), body=json.dumps({"Is Set": "N", "Formatted Value": "0", "Value": ""}), repeat=True)


async def main():
    cfg = tempfile.mkdtemp()
    (pathlib.Path(cfg) / "custom_components").symlink_to(ROOT / "custom_components")
    hass = HomeAssistant(cfg)
    loader.async_setup(hass)
    from homeassistant import bootstrap
    from homeassistant.config import async_hass_config_yaml
    hass.config.skip_pip = True
    await bootstrap.async_from_config_dict({"homeassistant": {}}, hass)
    await hass.async_start()

    with aioresponses() as m:
        mock_api(m)
        result = await hass.config_entries.flow.async_init("livestuff", context={"source": "user"})
        assert result["type"] == "form" and result["step_id"] == "user", result
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"base_url": B, "username": "wreuvers", "password": "pw"}
        )
        assert result["step_id"] == "cloud", result
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"cloud_dri": "/wreuvers/Generators", "scan_interval": 15, "include_subclouds": True}
        )
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done()
        entry = result["result"]
        print("entry:", entry.title, entry.unique_id, entry.state)

        # duplicate
        dup = await hass.config_entries.flow.async_init("livestuff", context={"source": "user"})
        dup = await hass.config_entries.flow.async_configure(dup["flow_id"], {"base_url": B, "username": "wreuvers", "password": "pw"})
        dup = await hass.config_entries.flow.async_configure(dup["flow_id"], {"custom_cloud_dri": "https://livestuff.com/wreuvers/Generators"})
        print("duplicate:", dup["type"], dup.get("reason"))

        states = sorted(hass.states.async_all(), key=lambda s: s.entity_id)
        for s in states:
            if s.entity_id.split(".")[0] in ("select", "sensor", "button"):
                print(f"  {s.entity_id} = {s.state}")
        sel = hass.states.get("select.livestuff_generators_active_item")
        assert sel is not None
        print("select options:", sel.attributes["options"])
        await hass.services.async_call("select", "select_option", {"entity_id": sel.entity_id, "option": "Honda EU3200i Generator"}, blocking=True)
        sel = hass.states.get(sel.entity_id)
        print("selected:", sel.state, "| dri:", sel.attributes["dri"], "| schedules:", [x["name"] for x in sel.attributes["maintenance_schedules"]])
        assert hass.services.has_service("livestuff", "set_field") and hass.services.has_service("livestuff", "refresh")
        await hass.services.async_call("livestuff", "refresh", {}, blocking=True)
        print("services ok")
        assert await hass.config_entries.async_unload(entry.entry_id)
        print("unload ok")
    await hass.async_stop()


asyncio.run(main())
