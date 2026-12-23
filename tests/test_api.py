"""LiveStuffClient tests against sanitized fixtures of real live response shapes."""

import json
from urllib.parse import parse_qs, urlsplit

import aiohttp
import pytest
from aioresponses import aioresponses

from conftest import load, raw
from custom_components.livestuff.api import (
    LiveStuffAuthError,
    LiveStuffClient,
    LiveStuffNotFoundError,
    encode_field_name,
    fields_param,
    normalize_dri,
    parse_json_body,
    single_field_value,
    to_number,
)

B = "https://api.livestuff.com"
LOGIN_HEADERS = {"Set-Cookie": "LSSID=abc123; Path=/"}
WS = "\r\n\r\n      \t   \r\n\t\t\r\n"


def make_client(session):
    return LiveStuffClient(session, B, "wreuvers", "secret")


def test_normalize_dri():
    assert normalize_dri("https://livestuff.com/wreuvers/Generators") == "/wreuvers/Generators"
    assert normalize_dri("https://livestuff.com//wreuvers/FetchFromCetevil") == "/wreuvers/FetchFromCetevil"
    assert normalize_dri("wreuvers/Generators/") == "/wreuvers/Generators"
    assert normalize_dri("/wreuvers/Generators") == "/wreuvers/Generators"


def test_parse_json_body_leading_whitespace():
    text = WS + json.dumps(load("wgen9500df_getclouds"))
    data = parse_json_body(text)
    assert "Results" in data
    # GetClouds "Items" count does not match len(Results)
    assert data["Items"] != len(data["Results"])


def test_fields_param_has_no_spaces():
    assert fields_param(["Name", "Runtime Hours", "Power Rating"]) == "Name,Runtime Hours,Power Rating"


def test_single_field_zero_readback():
    info = load("firstoilchange_getfieldvalue_lastdone")
    assert info["Value"] == "" and info["Formatted Value"] == "0" and info["Is Set"] == "Y"
    assert single_field_value(info) == "0"
    unset = load("wgen9500df_getfieldvalue_safecontinuouslimit")
    assert unset["Is Set"] == "N"
    assert single_field_value(unset) is None
    assert single_field_value(load("honda_ms_lastdone")) is None


def test_to_number():
    assert to_number("") is None
    assert to_number(None) is None
    assert to_number(0) == 0
    assert to_number("6.60 gal") == 6.6
    assert to_number("17,500") == 17500


async def test_login_success_and_failure():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", status=200, body=WS + json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            c = make_client(s)
            res = await c.async_login()
            assert res["Username"] == "wreuvers"
            assert c.user_dri == "/wreuvers"
        with aioresponses() as m:
            # failed login: HTTP 200, {"Result": false}, no cookie
            m.post(f"{B}/login.do", status=200, body='\n{\n  "Result": false\n}\n')
            with pytest.raises(LiveStuffAuthError):
                await make_client(s).async_login()


async def test_get_items_uses_getitems_with_fields():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            m.get(
                f"{B}/wreuvers/Generators/GetItems.json?Fields=Name%2CModel%2CRuntime+Hours",
                body=json.dumps(load("generators_getitems_fields")),
            )
            c = make_client(s)
            items = await c.async_get_items("/wreuvers/Generators", ["Name", "Model", "Runtime Hours"])
            assert len(items) == 4
            names = {i["name"] for i in items}
            assert "Westinghouse WGen9500DF" in names
            w = next(i for i in items if i["name"] == "Westinghouse WGen9500DF")
            assert w["dri"] == "/wreuvers/Generators/WestinghouseWGen9500DF"
            assert w["fields"]["Runtime Hours"] == 2
            assert w["fields"]["Model"] == "WGen9500DF"
            urls = [str(k[1]) for k in m.requests]
            assert not any("QuickItems" in u for u in urls)
            req = next(u for u in urls if "GetItems" in u)
            fields = parse_qs(urlsplit(req).query)["Fields"][0]
            assert ", " not in fields


async def test_subcloud_discovery_dynamic_dris():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            m.get(
                f"{B}/wreuvers/Generators/WestinghouseWGen75007500WattPortableGenerator/GetClouds.json",
                body=WS + json.dumps(load("wgen7500_getclouds")),
            )
            clouds = await make_client(s).async_get_clouds(
                "https://livestuff.com/wreuvers/Generators/WestinghouseWGen75007500WattPortableGenerator"
            )
            dris = [c["dri"] for c in clouds]
            assert any(d.startswith("/wreuvers/LittleHogEquipment/") for d in dris)
            ms = next(c for c in clouds if c["name"] == "Maintenance Schedule")
            assert ms["dri"].endswith("/MaintenanceSchedule")


async def test_maintenance_schedule_items_and_empty_cloud():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            m.get(
                f"{B}/wreuvers/Generators/WestinghouseWGen9500DF/MaintenanceSchedule/GetItems.json",
                body=json.dumps(load("westinghousewgen9500df_ms_getitems_fields")),
            )
            m.get(
                f"{B}/wreuvers/Generators/WestinghouseWGen75007500WattPortableGenerator/MaintenanceSchedule/GetItems.json",
                body=json.dumps(load("westinghousewgen75007500wattportablegenerator_ms_getitems_fields")),
            )
            c = make_client(s)
            items = await c.async_get_items("/wreuvers/Generators/WestinghouseWGen9500DF/MaintenanceSchedule")
            assert sorted(i["name"] for i in items) == ["First Oil Change", "Oil Change"]
            first = next(i for i in items if i["name"] == "First Oil Change")
            assert first["fields"]["Recurrence"] == "One-Off"
            assert first["fields"]["Last Done Hours"] == 0
            assert next(i for i in items if i["name"] == "Oil Change")["fields"]["Recurrence"] == "Recurring"
            assert await c.async_get_items(
                "/wreuvers/Generators/WestinghouseWGen75007500WattPortableGenerator/MaintenanceSchedule"
            ) == []


async def test_get_field_values_falls_back_to_single_field():
    oc = "/wreuvers/Generators/WestinghouseWGen9500DF/MaintenanceSchedule/OilChange"
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            m.get(f"{B}{oc}/GetFieldValue.json?Field=Last+Done+Hours", body=json.dumps(load("firstoilchange_getfieldvalue_lastdone")))
            m.get(
                f"{B}/wreuvers/Generators/WestinghouseWGen9500DF/GetFieldValue.json?Field=Safe+Continuous+Limit",
                body=json.dumps(load("wgen9500df_getfieldvalue_safecontinuouslimit")),
            )
            c = make_client(s)
            vals = await c.async_get_field_values(oc, ["Last Done Hours"])
            assert vals == {"Last Done Hours": "0"}
            vals = await c.async_get_field_values("/wreuvers/Generators/WestinghouseWGen9500DF", ["Safe Continuous Limit"])
            assert vals == {"Safe Continuous Limit": None}


async def test_resolve_unset_numbers():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            m.get(
                f"{B}/wreuvers/Generators/HondaEU3200iGenerator/MaintenanceSchedule/OilChange/GetFieldValue.json?Field=Last+Done+Hours",
                body=json.dumps(load("honda_ms_lastdone")),
            )
            m.get(
                f"{B}/wreuvers/Generators/WestinghouseWGen9500DF/MaintenanceSchedule/OilChange/GetFieldValue.json?Field=Last+Done+Hours",
                body=json.dumps(load("firstoilchange_getfieldvalue_lastdone")),
            )
            c = make_client(s)
            f1 = {"Last Done Hours": 0}
            await c.async_resolve_unset_numbers(
                "/wreuvers/Generators/HondaEU3200iGenerator/MaintenanceSchedule/OilChange", f1, ["Last Done Hours"]
            )
            assert f1["Last Done Hours"] is None
            f2 = {"Last Done Hours": 0}
            await c.async_resolve_unset_numbers(
                "/wreuvers/Generators/WestinghouseWGen9500DF/MaintenanceSchedule/OilChange", f2, ["Last Done Hours"]
            )
            assert f2["Last Done Hours"] == 0


def test_encode_field_name():
    assert encode_field_name("Runtime Hours") == "Runtime%20Hours"


async def test_set_field_payload_url_encoded():
    dri = "/wreuvers/Generators/WestinghouseWGen9500DF"
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            m.post(f"{B}{dri}/SetField.json", body='{"Result": true}')
            await make_client(s).async_set_field(dri, "Runtime Hours", 2.5)
            call = m.requests[("POST", __import__("yarl").URL(f"{B}{dri}/SetField.json"))][0]
            assert call.kwargs["json"] == {"Field": "Runtime%20Hours", "Value": "2.5"}


@pytest.mark.parametrize(
    "expired",
    [
        {"status": 401, "body": ""},
        {"status": 403, "body": ""},
        {"status": 302, "headers": {"Location": "/login.do"}},
        {"status": 200, "body": "<html><body>Please log in</body></html>"},
        {"status": 200, "body": '{"Result": false}'},
    ],
)
async def test_relogin_on_expired_session(expired):
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS, repeat=True)
            m.get(f"{B}/wreuvers/Generators/GetItems.json", **expired)
            m.get(f"{B}/wreuvers/Generators/GetItems.json", body=json.dumps(load("generators_getitems")))
            items = await make_client(s).async_get_items("/wreuvers/Generators")
            assert len(items) == 4
            logins = m.requests[("POST", __import__("yarl").URL(f"{B}/login.do"))]
            assert len(logins) == 2


async def test_relogin_gives_up_after_retry():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS, repeat=True)
            m.get(f"{B}/wreuvers/Generators/GetItems.json", status=401, repeat=True)
            with pytest.raises(LiveStuffAuthError):
                await make_client(s).async_get_items("/wreuvers/Generators")


async def test_not_found():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            m.get(f"{B}/wreuvers/NoSuch/GetItems.json", status=404, body="<html>Page Not Found</html>")
            with pytest.raises(LiveStuffNotFoundError):
                await make_client(s).async_get_items("/wreuvers/NoSuch")


async def test_pagination_uses_pagenumber():
    page1 = {"Items": 1, "Page": 1, "Available_Pages": 2, "Results": [{"Name": "A", "DRI": "https://livestuff.com/u/C/A"}]}
    page2 = {"Items": 1, "Page": 2, "Available_Pages": 2, "Results": [{"Name": "B", "DRI": "https://livestuff.com/u/C/B"}]}
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            m.get(f"{B}/u/C/GetItems.json", body=json.dumps(page1))
            m.get(f"{B}/u/C/GetItems.json?PageNumber=2", body=json.dumps(page2))
            items = await make_client(s).async_get_items("/u/C")
            assert [i["name"] for i in items] == ["A", "B"]


async def test_top_level_clouds_include_navigation_clouds():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        with aioresponses() as m:
            m.post(f"{B}/login.do", body=json.dumps(load("login_ok")), headers=LOGIN_HEADERS)
            m.get(f"{B}/wreuvers/GetClouds.json", body=WS + json.dumps(load("user_getclouds")))
            nav = {"Items": 1, "Available_Pages": 1, "Results": [
                {"Name": "Generators", "DRI": "https://livestuff.com/wreuvers/Generators"},
                {"Name": "Late Cloud", "DRI": "https://livestuff.com/wreuvers/LateCloud"},
            ]}
            m.get(f"{B}/wreuvers/NavigationClouds/GetItems.json", body=json.dumps(nav))
            clouds = await make_client(s).async_get_top_level_clouds()
            dris = [c["dri"] for c in clouds]
            assert dris.count("/wreuvers/Generators") == 1
            assert "/wreuvers/LateCloud" in dris
