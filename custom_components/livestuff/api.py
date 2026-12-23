"""Async client for the LiveStuff API (generic for any LiveStuff cloud)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

from .const import SESSION_COOKIE

_LOGGER = logging.getLogger(__name__)

_TIMEOUT = aiohttp.ClientTimeout(total=60)
_MAX_PAGES = 50


class LiveStuffError(Exception):
    """Base error for LiveStuff API problems."""


class LiveStuffAuthError(LiveStuffError):
    """Authentication failed."""


class LiveStuffConnectionError(LiveStuffError):
    """Could not reach the LiveStuff server."""


class LiveStuffNotFoundError(LiveStuffError):
    """The requested DRI does not exist."""


def normalize_dri(dri: str) -> str:
    """Return a DRI as an absolute path, without scheme/host or trailing slash.

    LiveStuff returns DRIs as full URLs (https://livestuff.com/wreuvers/...)
    and occasionally with a doubled slash (https://livestuff.com//wreuvers/x).
    """
    dri = (dri or "").strip()
    if not dri:
        return ""
    if "://" in dri:
        dri = urlsplit(dri).path
    dri = re.sub(r"/{2,}", "/", "/" + dri.lstrip("/"))
    if len(dri) > 1:
        dri = dri.rstrip("/")
    return dri


def dri_slug(dri: str) -> str:
    """Return the last path segment of a DRI."""
    return normalize_dri(dri).rsplit("/", 1)[-1]


def parse_json_body(text: str) -> Any:
    """Parse a LiveStuff JSON body, tolerating leading whitespace/template output.

    Some .json endpoints (e.g. GetClouds.json) prefix the JSON document with
    thousands of whitespace characters.
    """
    stripped = text.lstrip("\ufeff \t\r\n")
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except ValueError:
        starts = [i for i in (stripped.find("{"), stripped.find("[")) if i >= 0]
        if not starts:
            raise LiveStuffError("LiveStuff returned a non-JSON response") from None
        try:
            obj, _ = json.JSONDecoder().raw_decode(stripped[min(starts) :])
            return obj
        except ValueError:
            raise LiveStuffError("LiveStuff returned malformed JSON") from None


def to_number(value: Any) -> float | int | None:
    """Convert a LiveStuff value to a number, or None when unset/non-numeric."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() else value
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    match = re.match(r"^[-+]?\d*\.?\d+", text)
    if not match or match.group(0) in ("", "+", "-", ".", "+.", "-."):
        return None
    try:
        num = float(match.group(0))
    except ValueError:
        return None
    return int(num) if num.is_integer() else num


def encode_field_name(field: str) -> str:
    """URL-encode a field name the way SetField.json expects (space -> %20)."""
    return quote(field, safe="")


def fields_param(fields: list[str] | tuple[str, ...]) -> str:
    """Join field names for the Fields parameter (comma separated, no spaces).

    With spaces after commas LiveStuff returns keys with a leading space and
    empty values.
    """
    return ",".join(dict.fromkeys(f.strip() for f in fields if f and f.strip()))


def _results(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        res = payload.get("Results")
        if isinstance(res, list):
            return [r for r in res if isinstance(r, dict)]
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    return []


_META_KEYS = (
    "Tag",
    "Rank",
    "Link Date",
    "Id",
    "DRI",
    "URI",
    "Object Id",
    "Name",
)


def parse_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Normalize an item/cloud entry from GetItems.json / GetClouds.json."""
    dri = entry.get("DRI") or entry.get("URI")
    if not dri and isinstance(entry.get("Intersection"), dict):
        dri = entry["Intersection"].get("Direct Resource Identifier")
    raw_fields = entry.get("Fields") if isinstance(entry.get("Fields"), dict) else {}
    fields = {str(k).strip(): v for k, v in raw_fields.items()}
    # Requested fields are also repeated as top-level keys on the item.
    for key, value in entry.items():
        if key in ("Fields", "Object", "Intersection") or isinstance(value, (dict, list)):
            continue
        if key.strip() not in fields and key not in _META_KEYS:
            fields[key.strip()] = value
    name = entry.get("Name") or fields.get("Name") or dri_slug(dri or "")
    item_id = entry.get("Id")
    if item_id is None and isinstance(entry.get("Intersection"), dict):
        item_id = entry["Intersection"].get("Id")
    return {
        "name": str(name).strip(),
        "dri": normalize_dri(dri or ""),
        "id": item_id,
        "object_id": entry.get("Object Id"),
        "fields": fields,
    }


def single_field_value(info: dict[str, Any]) -> Any:
    """Extract the value from a GetFieldValue.json response.

    Numeric 0 is returned as "" in "Value" but "0" in "Formatted Value".
    Unset fields ("Is Set" == "N") return None.
    """
    if not info:
        return None
    if str(info.get("Is Set", "Y")).upper() == "N":
        return None
    value = info.get("Value")
    formatted = info.get("Formatted Value")
    if (value is None or value == "") and formatted not in (None, ""):
        return formatted
    if value == "":
        return None
    return value


class LiveStuffClient:
    """Async LiveStuff client using an aiohttp session and the LSSID cookie."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        username: str,
        password: str,
    ) -> None:
        self._session = session
        self.base_url = base_url.rstrip("/")
        self._username = username
        self._password = password
        self._logged_in = False
        self._login_lock = asyncio.Lock()
        self.user_dri: str | None = None
        self.user_name: str | None = None

    # ------------------------------------------------------------------ auth
    async def async_login(self) -> dict[str, Any]:
        """Log in with POST /login.do and store the LSSID session cookie."""
        async with self._login_lock:
            return await self._login_locked()

    async def _login_locked(self) -> dict[str, Any]:
        self._session.cookie_jar.clear()
        try:
            resp = await self._session.post(
                f"{self.base_url}/login.do",
                data={"UserName": self._username, "Password": self._password},
                timeout=_TIMEOUT,
                allow_redirects=False,
            )
            text = await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise LiveStuffConnectionError(f"Cannot connect to LiveStuff: {err}") from err
        if resp.status >= 500:
            raise LiveStuffConnectionError(f"LiveStuff login returned HTTP {resp.status}")
        try:
            payload = parse_json_body(text)
        except LiveStuffError:
            payload = None
        result = payload.get("Result") if isinstance(payload, dict) else None
        has_cookie = any(c.key == SESSION_COOKIE for c in self._session.cookie_jar) or any(
            v.startswith(f"{SESSION_COOKIE}=") for v in resp.headers.getall("Set-Cookie", [])
        )
        # A failed login still returns HTTP 200 with {"Result": false} and no cookie.
        if resp.status != 200 or not isinstance(result, dict) or not has_cookie:
            self._logged_in = False
            raise LiveStuffAuthError("LiveStuff login failed: invalid username or password")
        self._logged_in = True
        self.user_dri = normalize_dri(result.get("Direct Resource Identifier", "")) or (
            "/" + self._username
        )
        self.user_name = result.get("Formatted Name")
        return result

    # --------------------------------------------------------------- request
    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: Any = None,
        json_body: Any = None,
        retry: bool = True,
    ) -> Any:
        if not self._logged_in:
            await self.async_login()
        url = f"{self.base_url}{path}"
        try:
            resp = await self._session.request(
                method,
                url,
                params=params,
                data=data,
                json=json_body,
                timeout=_TIMEOUT,
                allow_redirects=False,
            )
            text = await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise LiveStuffConnectionError(f"Cannot connect to LiveStuff: {err}") from err

        expired = resp.status in (301, 302, 303, 307, 308, 401, 403) or "login" in resp.headers.get(
            "Location", ""
        ).lower()
        payload: Any = None
        if not expired:
            if resp.status == 404:
                raise LiveStuffNotFoundError(f"LiveStuff DRI not found: {path}")
            if resp.status >= 400:
                raise LiveStuffError(f"LiveStuff returned HTTP {resp.status} for {path}")
            try:
                payload = parse_json_body(text)
            except LiveStuffError:
                # HTML (e.g. the login page) instead of JSON: treat as expired session.
                expired = True
            if isinstance(payload, dict) and payload.get("Result") is False:
                expired = True

        if expired:
            if not retry:
                raise LiveStuffAuthError(f"LiveStuff session rejected for {path}")
            _LOGGER.debug("LiveStuff session expired; logging in again")
            self._logged_in = False
            await self.async_login()
            return await self._request(
                method, path, params=params, data=data, json_body=json_body, retry=False
            )
        return payload

    # ----------------------------------------------------------------- reads
    async def _paged_results(
        self, path: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = 1
        while page <= _MAX_PAGES:
            p = dict(params or {})
            if page > 1:
                p["PageNumber"] = page  # LiveStuff paginates with PageNumber, not Page
            payload = await self._request("GET", path, params=p or None)
            out.extend(_results(payload))
            available = 1
            if isinstance(payload, dict):
                try:
                    available = int(payload.get("Available_Pages") or 1)
                except (TypeError, ValueError):
                    available = 1
            if page >= available:
                break
            page += 1
        return out

    @staticmethod
    def _dedupe(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in entries:
            parsed = parse_entry(entry)
            if parsed["dri"] and parsed["dri"] not in seen:
                seen.add(parsed["dri"])
                out.append(parsed)
        return out

    async def async_get_clouds(self, dri: str) -> list[dict[str, Any]]:
        """Return child clouds of a DRI via <dri>/GetClouds.json (DRIs are read, never built)."""
        dri = normalize_dri(dri)
        return self._dedupe(await self._paged_results(f"{dri}/GetClouds.json"))

    async def async_get_items(
        self, cloud_dri: str, fields: list[str] | tuple[str, ...] | None = None
    ) -> list[dict[str, Any]]:
        """Return items of a cloud via <cloud>/GetItems.json (QuickItems.json is avoided).

        When fields is given, their values are included in each item.
        """
        cloud_dri = normalize_dri(cloud_dri)
        params: dict[str, Any] = {}
        if fields:
            params["Fields"] = fields_param(fields)
        return self._dedupe(await self._paged_results(f"{cloud_dri}/GetItems.json", params))

    async def async_get_top_level_clouds(self) -> list[dict[str, Any]]:
        """Return the user's top-level clouds (user GetClouds plus all Navigation Clouds pages)."""
        if not self._logged_in:
            await self.async_login()
        user = self.user_dri or ("/" + self._username)
        clouds = await self.async_get_clouds(user)
        nav = next((c for c in clouds if c["name"].lower() == "navigation clouds"), None)
        nav_dri = nav["dri"] if nav else f"{user}/NavigationClouds"
        try:
            for item in await self.async_get_items(nav_dri):
                if item["dri"] and all(c["dri"] != item["dri"] for c in clouds):
                    clouds.append(item)
        except LiveStuffError as err:
            _LOGGER.debug("Could not list Navigation Clouds items: %s", err)
        return clouds

    async def async_get_field_labels(self, dri: str) -> list[str]:
        """Return field labels defined for a DRI via <dri>/GetFields.json."""
        payload = await self._request("GET", f"{normalize_dri(dri)}/GetFields.json")
        labels: list[str] = []
        if isinstance(payload, list):
            for f in payload:
                if isinstance(f, dict) and f.get("Label"):
                    labels.append(str(f["Label"]).strip())
        return list(dict.fromkeys(labels))

    async def async_get_field_value(self, dri: str, field: str) -> dict[str, Any]:
        """Read one field via <dri>/GetFieldValue.json?Field=..."""
        payload = await self._request(
            "GET",
            f"{normalize_dri(dri)}/GetFieldValue.json",
            params={"Field": field},
        )
        return payload if isinstance(payload, dict) else {}

    async def async_get_field_values(
        self, dri: str, fields: list[str] | tuple[str, ...]
    ) -> dict[str, Any]:
        """Read several fields of a single DRI.

        GET <dri>/GetFieldValues.json returns {} on the live API, and a form
        POST only honours a single field, so each field is read with
        GetFieldValue.json (which also distinguishes unset from 0).
        """
        out: dict[str, Any] = {}
        for field in dict.fromkeys(fields):
            out[field] = single_field_value(await self.async_get_field_value(dri, field))
        return out

    async def async_is_field_set(self, dri: str, field: str) -> bool:
        """Return True when GetFieldValue.json reports the field as set."""
        info = await self.async_get_field_value(dri, field)
        return str(info.get("Is Set", "")).upper() == "Y"

    async def async_resolve_unset_numbers(
        self, dri: str, fields: dict[str, Any], names: Any
    ) -> set[str]:
        """Set numeric fields that read back as 0 but are unset to None; return their names."""
        unset: set[str] = set()
        for name in names:
            if name in fields and fields[name] not in (None, "") and to_number(fields[name]) == 0:
                try:
                    if not await self.async_is_field_set(dri, name):
                        unset.add(name)
                        fields[name] = None
                except LiveStuffError as err:
                    _LOGGER.debug("Could not check Is Set for %s / %s: %s", dri, name, err)
        return unset

    # ---------------------------------------------------------------- writes
    async def async_set_field(self, dri: str, field: str, value: Any) -> Any:
        """Write a field via POST <dri>/SetField.json.

        Body: {"Field": "<URL-encoded field name>", "Value": "<string>"}.
        """
        body = {
            "Field": encode_field_name(field),
            "Value": "" if value is None else str(value),
        }
        return await self._request("POST", f"{normalize_dri(dri)}/SetField.json", json_body=body)
