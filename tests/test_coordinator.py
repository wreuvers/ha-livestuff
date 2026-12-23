"""Coordinator data model and maintenance hours-remaining tests (fixture-backed fake client)."""

from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from conftest import load
from custom_components.livestuff.api import normalize_dri, parse_entry
from custom_components.livestuff.coordinator import (
    LiveStuffCoordinator,
    build_schedule,
    is_maintenance_cloud,
    normalize_fields,
    schedule_display,
)

GENS = {
    "westinghousewgen9500df": "/wreuvers/Generators/WestinghouseWGen9500DF",
    "hondaeu3200igenerator": "/wreuvers/Generators/HondaEU3200iGenerator",
    "generacguardianultrasource17500": "/wreuvers/Generators/GeneracGuardianUltraSource17500",
    "westinghousewgen75007500wattportablegenerator": "/wreuvers/Generators/WestinghouseWGen75007500WattPortableGenerator",
}


class FakeClient:
    """Serves sanitized fixtures and records calls. Writes raise."""

    def __init__(self):
        self.calls = []
        self.single = {
            ("/wreuvers/Generators/WestinghouseWGen9500DF/MaintenanceSchedule/FirstOilChange", "Last Done Hours"): load(
                "firstoilchange_getfieldvalue_lastdone"
            ),
            ("/wreuvers/Generators/HondaEU3200iGenerator/MaintenanceSchedule/OilChange", "Last Done Hours"): load(
                "honda_ms_lastdone"
            ),
            ("/wreuvers/Generators/HondaEU3200iGenerator/MaintenanceSchedule/OilChange", "Next Due Hours"): load(
                "honda_ms_nextdue"
            ),
            ("/wreuvers/Generators/WestinghouseWGen9500DF", "Safe Continuous Limit"): load(
                "wgen9500df_getfieldvalue_safecontinuouslimit"
            ),
        }

    async def async_get_items(self, dri, fields=None):
        dri = normalize_dri(dri)
        self.calls.append(("GetItems", dri, tuple(fields or ())))
        if dri == "/wreuvers/Generators":
            data = load("generators_getitems_fields")
        else:
            key = dri.split("/")[3].lower()
            data = load(f"{key}_ms_getitems_fields") if dri.endswith("MaintenanceSchedule") else {
                "Results": [], "Available_Pages": 0
            }
        return [parse_entry(e) for e in data["Results"]]

    async def async_get_clouds(self, dri):
        dri = normalize_dri(dri)
        self.calls.append(("GetClouds", dri))
        key = dri.split("/")[3].lower()
        seen, out = set(), []
        for e in load(f"{key}_getclouds")["Results"]:
            p = parse_entry(e)
            if p["dri"] not in seen:
                seen.add(p["dri"])
                out.append(p)
        return out

    async def async_is_field_set(self, dri, field):
        self.calls.append(("GetFieldValue", dri, field))
        info = self.single.get((dri, field))
        if info is None:
            # not fixtured: on the live API a bulk 0 for these is "Not Set"
            return field not in ("Runtime Hours", "Safe Continuous Limit", "Charger Count", "Last Done Hours", "Next Due Hours")
        return info.get("Is Set") == "Y"

    async def async_resolve_unset_numbers(self, dri, fields, names):
        from custom_components.livestuff.api import LiveStuffClient

        return await LiveStuffClient.async_resolve_unset_numbers(self, dri, fields, names)

    async def async_set_field(self, *a):
        raise AssertionError("write attempted")


def make_coordinator(client, include_subclouds=True):
    coord = LiveStuffCoordinator.__new__(LiveStuffCoordinator)
    coord.client = client
    coord.cloud_dri = "/wreuvers/Generators"
    coord.cloud_name = "Generators"
    coord.include_subclouds = include_subclouds
    coord.entry = SimpleNamespace(entry_id="e1")
    return coord


async def test_coordinator_model_four_generators():
    client = FakeClient()
    data = await make_coordinator(client).async_fetch_cloud()
    items = data["items"]
    assert len(items) == 4
    assert set(items) == set(GENS.values())
    assert not any(c[0] == "QuickItems" for c in client.calls)
    # fields requested without spaces after commas is the client's job; coordinator passes the list
    assert all(c[2] for c in client.calls if c[0] == "GetItems")

    w = items["/wreuvers/Generators/WestinghouseWGen9500DF"]
    assert w["fields"]["Runtime Hours"] == 2
    assert w["fields"]["Service Status"] == "OK"
    assert w["fields"]["Safe Continuous Limit"] is None  # bulk 0 but Is Set N
    assert w["fields"]["Brand"] is None  # "" -> None
    rows = {s["name"]: s for s in w["maintenance_schedules"]}
    assert set(rows) == {"First Oil Change", "Oil Change"}
    first = rows["First Oil Change"]
    assert first["recurrence"] == "One-Off"
    assert (first["interval_hours"], first["last_done_hours"], first["next_due_hours"]) == (25, 0, 25)
    assert first["hours_remaining"] == 23
    assert first["display"] == "Due in 23 h"
    assert first["status"] == "Upcoming"
    rec = rows["Oil Change"]
    assert rec["recurrence"] == "Recurring"
    assert rec["interval_hours"] == 50
    assert rec["next_due_hours"] is None and rec["next_due_hours_effective"] is None
    assert rec["display"] == "Scheduled (every 50 h)"
    assert "first_service_hours" not in rec

    h = items["/wreuvers/Generators/HondaEU3200iGenerator"]
    rows = {s["name"]: s for s in h["maintenance_schedules"]}
    assert rows["First Oil Change"]["recurrence"] == "One-Off"
    assert rows["First Oil Change"]["interval_hours"] == 20
    assert rows["First Oil Change"]["next_due_hours_effective"] == 20
    assert rows["First Oil Change"]["display"] == "Scheduled (due at 20 h)"  # Runtime Hours unset
    assert rows["Oil Change"]["recurrence"] == "Recurring"
    assert rows["Oil Change"]["interval_hours"] == 100
    assert rows["Oil Change"]["display"] == "Scheduled (every 100 h)"

    g = items["/wreuvers/Generators/GeneracGuardianUltraSource17500"]
    assert g["fields"]["Brand"] == "GENERAC"
    rows = {s["name"]: s for s in g["maintenance_schedules"]}
    assert rows["First Oil Change"]["display"] == "Scheduled (due at 8 h)"
    assert rows["Oil Change"]["display"] == "Scheduled (every 100 h)"
    # moved item keeps old sub-cloud prefixes, discovered via GetClouds
    assert any(d.startswith("/wreuvers/LittleHogEquipment/") for d in g["subclouds"])

    w7 = items["/wreuvers/Generators/WestinghouseWGen75007500WattPortableGenerator"]
    assert w7["maintenance_schedules"] == []
    assert any(d.startswith("/wreuvers/LittleHogEquipment/") for d in w7["subclouds"])

    all_rows = [s for i in items.values() for s in i["maintenance_schedules"]]
    assert len(all_rows) == 6
    # Recurrence is requested; First Service Hours is no longer requested
    ms_calls = [c for c in client.calls if c[0] == "GetItems" and c[1].endswith("MaintenanceSchedule")]
    assert ms_calls and all("Recurrence" in c[2] and "First Service Hours" not in c[2] for c in ms_calls)


async def test_schedule_attributes_expose_recurrence():
    from custom_components.livestuff.entity import item_attributes, schedule_attributes

    data = await make_coordinator(FakeClient()).async_fetch_cloud()
    attrs = item_attributes(data["items"]["/wreuvers/Generators/WestinghouseWGen9500DF"])
    got = {s["name"]: s["recurrence"] for s in attrs["maintenance_schedules"]}
    assert got == {"Oil Change": "Recurring", "First Oil Change": "One-Off"}
    for s in data["items"]["/wreuvers/Generators/HondaEU3200iGenerator"]["maintenance_schedules"]:
        assert "recurrence" in schedule_attributes(s)


async def test_include_subclouds_false_skips_subclouds():
    client = FakeClient()
    data = await make_coordinator(client, include_subclouds=False).async_fetch_cloud()
    assert all(not i["subclouds"] for i in data["items"].values())
    assert not any(c[0] == "GetClouds" for c in client.calls)


def _sched(fields, runtime):
    parent = {"name": "G", "dri": "/g", "fields": {"Runtime Hours": runtime}}
    return build_schedule(parent, {"dri": "/g/MaintenanceSchedule"}, {"name": "Oil Change", "dri": "/g/MaintenanceSchedule/OilChange", "id": 1, "fields": fields})


@pytest.mark.parametrize(
    "fields,runtime,remaining,display",
    [
        # One-Off rows
        ({"Recurrence": "One-Off", "Interval Hours": 25, "Next Due Hours": 25, "Status": "Upcoming"}, 2, 23, "Due in 23 h"),
        ({"Recurrence": "One-Off", "Interval Hours": 25, "Next Due Hours": 25}, 25, 0, "Due now"),
        ({"Recurrence": "One-Off", "Interval Hours": 25, "Next Due Hours": 25}, 30, -5, "Overdue by 5 h"),
        ({"Recurrence": "One-Off", "Interval Hours": 20, "Status": "Scheduled"}, None, None, "Scheduled (due at 20 h)"),
        ({"Recurrence": "One-Off", "Interval Hours": 20, "Status": "Scheduled"}, 5, 15, "Due in 15 h"),
        ({"Recurrence": "One-Off", "Interval Hours": 25, "Next Due Hours": 25}, None, None, "Due at 25 h"),
        # Recurring rows
        ({"Recurrence": "Recurring", "Interval Hours": 50, "Status": "Scheduled"}, 2, None, "Scheduled (every 50 h)"),
        ({"Recurrence": "Recurring", "Interval Hours": 50, "Status": "Scheduled"}, None, None, "Scheduled (every 50 h)"),
        ({"Recurrence": "Recurring", "Interval Hours": 50, "Next Due Hours": 75}, 60, 15, "Due in 15 h"),
        ({"Recurrence": "Recurring", "Interval Hours": 50, "Last Done Hours": 25}, 60, 15, "Due in 15 h"),
        ({"Recurrence": "Recurring", "Interval Hours": 100}, None, None, "Every 100 h"),
        # Legacy rows without Recurrence
        ({"First Service Hours": 20, "Interval Hours": 100}, 5, 15, "Due in 15 h"),
        ({"Next Due Hours": "50"}, "12.5", 37.5, "Due in 37.5 h"),
        ({"Status": "Scheduled"}, None, None, "Scheduled"),
        ({}, None, None, "Unknown"),
    ],
)
def test_hours_remaining(fields, runtime, remaining, display):
    s = _sched(fields, runtime)
    assert s["hours_remaining"] == remaining
    assert s["display"] == display


def test_recurrence_normalized():
    assert _sched({"Recurrence": " One-Off "}, None)["recurrence"] == "One-Off"
    assert _sched({}, None)["recurrence"] is None


def test_normalize_fields_empty_string():
    assert normalize_fields({"Last Done Hours": "", " Brand ": " Honda ", "X": 0}) == {
        "Last Done Hours": None, "Brand": "Honda", "X": 0
    }


def test_is_maintenance_cloud():
    assert is_maintenance_cloud({"name": "Maintenance Schedule", "dri": "/a/b/MaintenanceSchedule"})
    assert not is_maintenance_cloud({"name": "Spare Parts", "dri": "/a/b/SpareParts"})
