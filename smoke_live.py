"""Read-only live smoke test of LiveStuffClient against api.livestuff.com.

Uses LIVESTUFF_WREUVERS_PASSWORD (user wreuvers) from the environment; never prints it.
Only login.do and GET endpoints are called.
"""

from __future__ import annotations

import asyncio
import os
import sys

import aiohttp

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from custom_components.livestuff.api import LiveStuffClient  # noqa: E402
from custom_components.livestuff.coordinator import LiveStuffCoordinator  # noqa: E402

CLOUD = "/wreuvers/Generators"


class _Entry:
    entry_id = "smoke"
    data = {"cloud_dri": CLOUD, "cloud_name": "Generators"}
    options: dict = {}


async def main() -> int:
    jar = aiohttp.CookieJar(unsafe=True)
    async with aiohttp.ClientSession(cookie_jar=jar) as session:
        client = LiveStuffClient(
            session, "https://api.livestuff.com", "wreuvers", os.environ["LIVESTUFF_WREUVERS_PASSWORD"]
        )
        res = await client.async_login()
        print("login ok; user dri:", client.user_dri, "| name:", client.user_name)
        top = await client.async_get_top_level_clouds()
        print("top-level clouds:", len(top), "| Generators listed:", any(c["dri"] == CLOUD for c in top))

        coord = LiveStuffCoordinator.__new__(LiveStuffCoordinator)
        coord.client = client
        coord.cloud_dri = CLOUD
        coord.cloud_name = "Generators"
        coord.include_subclouds = True
        data = await coord.async_fetch_cloud()

        items = data["items"]
        print(f"items in {CLOUD}: {len(items)}")
        errors = 0
        for dri, item in items.items():
            f = item["fields"]
            print(f"\n- {item['name']} | {dri} | id {item['id']}")
            keys = ["Brand", "Model", "Serial Number", "Power Rating", "Rated Power", "Max Power Output",
                    "Safe Continuous Limit", "Charger Count", "Runtime Hours", "Service Status",
                    "Fuel Capacity", "Voltage", "Fuel Type", "Location", "Object Status", "Category"]
            print("   fields:", {k: f.get(k) for k in keys})
            print("   sub-clouds:", [(s["name"], s["dri"]) for s in item["subclouds"].values()])
            for s in item["maintenance_schedules"]:
                print(f"   schedule: {s['name']} | {s['dri']} | recurrence={s['recurrence']} "
                      f"interval={s['interval_hours']} last={s['last_done_hours']} next={s['next_due_hours']} "
                      f"next_eff={s['next_due_hours_effective']} status={s['status']} -> {s['display']}")
        if len(items) != 4:
            errors += 1
            print("ERROR: expected 4 generators")
        rows = sum(len(i["maintenance_schedules"]) for i in items.values())
        print(f"\nmaintenance schedule rows: {rows}")
        if rows != 6:
            errors += 1
            print("ERROR: expected 6 maintenance schedule rows")
        print("\nerrors:", errors)
        return errors


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
