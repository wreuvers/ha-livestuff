# LiveStuff for Home Assistant

A HACS custom integration that brings any [LiveStuff](https://livestuff.com) cloud into Home Assistant. It was built for the Little Hog Cay **Generators** cloud (`/wreuvers/Generators`) and its **Maintenance Schedule** sub-clouds, but it works with any cloud.

## Installation (HACS)

1. In HACS, open the three-dot menu and choose **Custom repositories**.
2. Add `https://github.com/wreuvers/ha-livestuff` with category **Integration**.
3. Install **LiveStuff** and restart Home Assistant.

To install manually, copy `custom_components/livestuff` into `<config>/custom_components/` and restart Home Assistant.

## Configuration

Go to **Settings > Devices & services > Add integration > LiveStuff**.

1. **Connect**: enter the Base URL (default `https://api.livestuff.com`), your username and your password. The integration checks the login with `login.do` and then loads your top-level clouds.
2. **Cloud**: pick a cloud from the dropdown, or type a custom cloud DRI such as `/wreuvers/Generators`. Set the scan interval in minutes (default 15) and choose whether to include sub-clouds.

Each cloud is a separate config entry, unique per base URL, username and cloud DRI, so you can add several clouds. To change the scan interval or sub-cloud inclusion later, use **Configure** on the entry.

## Entities

For a cloud named Generators:

| Entity | Description |
| --- | --- |
| `select.livestuff_generators_active_item` | Lists every item in the cloud. The selected item's fields, DRI, sub-clouds and maintenance schedules appear as attributes. The selection is restored after a restart. |
| `button.livestuff_generators_refresh` | Syncs the cloud immediately. |
| Item status sensor (one per item device) | Shows `Service Status`, otherwise `Status`, otherwise `OK`. Its attributes hold all item fields, `dri`, `item_id` and `maintenance_schedules`. |
| `sensor.livestuff_generators_<item>_power_rating` and similar | Created when the field is set: Power Rating (W), Max Power Output (W), Safe Continuous Limit (W), Charger Count, Runtime Hours (h). |
| `sensor.livestuff_generators_<item>_first_oil_change`, `sensor.livestuff_generators_<item>_oil_change` | One per maintenance schedule row. Each row has a `recurrence` of `One-Off` or `Recurring`. When Next Due Hours and the generator's Runtime Hours are both set, the state is the hours remaining, for example `Due in 23 h`, `Due now` or `Overdue by 2 h` (Next Due Hours minus Runtime Hours). When Next Due Hours is empty: a **One-Off** row (for example `First Oil Change`) uses its Interval Hours as the hour it is due, giving `Due in X h` if Runtime Hours is set, otherwise `Scheduled (due at <Interval Hours> h)`; a **Recurring** row (for example `Oil Change`) shows `Scheduled (every <Interval Hours> h)`, or uses Last Done Hours plus Interval Hours once Last Done Hours is set. Older rows without `Recurrence` still fall back to First Service Hours if that field is present. Attributes: `recurrence`, `interval_hours`, `last_done_hours`, `next_due_hours`, `duration`, `status`, `dri`. |

Each item gets its own device, linked to the cloud hub device. When they are set, Brand, Model and Serial Number become the device's manufacturer, model and serial number.

## Services

### `livestuff.set_field`

Writes a field with `POST <dri>/SetField.json` and then refreshes.

    action: livestuff.set_field
    data:
      dri: /wreuvers/Generators/WestinghouseWGen9500DF
      field: Runtime Hours
      value: "2.5"

You can give `entity_id` instead of `dri`. The DRI is then taken from that entity's `dri` attribute.

### `livestuff.refresh`

Fetches the configured cloud or clouds immediately. Optionally pass `config_entry_id` to refresh just one.

## API notes

- Items are read with `GetItems.json`, because `QuickItems.json` returns HTTP 500 for some sub-clouds.
- Sub-cloud DRIs are always discovered through `<item>/GetClouds.json`, because moved items keep their original sub-cloud paths.
- If the session expires, the integration logs in again automatically.

## License

MIT
