# CARWINGS Bridge

A Home Assistant custom integration that exposes a configured HA script as an
[OpenCARWINGS custom data channel](https://opencarwings.viaaq.eu/static/docs/datachannels/custom-channel/).
No extra server, HA access token, YAML integration configuration or custom frontend
is required. Your HA instance must be reachable over public HTTPS (for example,
through Securicloud). The configured script owns all application-specific logic.

## v0.4.1

- Compact channel creation and editing. Configure the icon and location separately.
- Channel settings menu summarizes execution mode, radius restriction, cooldown,
  and default/custom icon status.
- Manage channel icon shows the current optimized PNG and size. Keep, replace
  (with a preview before confirmation), or reset to default. Preview links are
  image-only, short-lived (10 minutes), and do not contain the command token.
- Location restriction first asks Disabled / Inside / Outside; the native HA map
  appears only for the latter two. Map tiles remain the responsibility of HA.
- Existing settings, custom icons, and effective webhook tokens are unchanged
  by upgrade. Editing icon or location preserves the execution mode; changing
  the location restriction takes effect immediately on save.

## v0.4.0

- Script-only configuration; no separate entity or automation channels.
- Per-channel generic default icon or user-uploaded PNG/JPEG, automatically fitted
  to a 30 × 30 pixel canvas and at most 1,800 bytes. Image processing runs off the
  HA event loop. Upload limit: 5 MiB and 16 million source pixels.
- Optional geofence: Disabled / Inside configured radius / Outside configured radius.
- Native HA map and radius selector (meters), initially centered on HA Home with
  a 200 m radius. Default mode is Disabled; the map is ignored in that mode.
- Documented vehicle request fields exposed to the script as `carwings`.
- Existing script channels retain their effective webhook tokens, names, scripts,
  cooldown and execution settings. Until configured, their geofence is disabled
  and their icon is generic. No slide images are generated automatically.
- Legacy entity/automation entries return a retirement message and execute
  nothing. Delete them or select a script in Edit configuration to reuse their URL.
  Reassigning a retired entry always starts in test mode.

## Install / upgrade

In HACS, add `https://github.com/securicloud/carwings-bridge` as a custom repository
of type Integration. Download the desired release and restart Home Assistant.
For an upgrade from v0.3.0 or v0.4.0, update/redownload the integration; do not uninstall or
remove your existing script entries. Refresh the browser after the restart if
old translations or icons are displayed. OpenCARWINGS and the head unit may also
cache favicons; refreshing the channel list or re-adding the favorite may be necessary.

Go to **Settings → Devices & services → Integrations → CARWINGS Bridge → Add service**
(or use Add integration for the first channel).

The script channel form appears directly. Configure:

| Setting | Description |
|---|---|
| Channel name | 1–32 characters |
| External HTTPS base URL | Public HA origin, no path or credentials |
| Script | The individual HA script to invoke directly |
| Shared cooldown group | Same string for scripts controlling the same resource; blank = per script |
| Cooldown seconds | 0–300; zero disables timed cooldown, not in-flight suppression |

Copy the generated secret URL into OpenCARWINGS. Submit the URL screen to finish
creating the channel. All new channels start in test mode, including read-only
scripts. In Configure → Edit script / execution / cooldown, select both execution and
risk-confirmation switches only after testing. Saving edit without enabling both execution switches
disarms the channel. Configure → Location restriction selects the mode, then the
point/radius if enabled. Configure → Manage channel icon displays the installed icon,
with options to keep, upload a replacement and confirm its preview, or reset.
If the frontend does not render the inline preview, use Open image separately. Changing the public origin changes the full URL; the webhook
path/token remains the same unless explicitly rotated. Rotate revokes the old
URL and disarms execution.

## Script response contract

Return a single slide dictionary, or a dictionary containing `slides` with one or
two slide dictionaries, using HA's `stop` / `response_variable` action. Example:

```yaml
alias: Example status
mode: parallel
sequence:
  - variables:
      result:
        title1: Home
        title2: Online
        tts: Home Assistant is online.
  - stop: Return result
    response_variable: result
```

The bridge invokes the individual script service with `blocking=True` and
`return_response=True`, not `script.turn_on`. The supported response fields are
`title1`, `title2` (required), `title3`, `onscreen`, `tts`, `bell`, `save`,
`map_point`, `phone_number`, and `img_base64`. `bell` and `save` default to false.
Text and payload limits are checked, and malformed responses are not retried.
A malformed response does not prove the script's actions did not run.

Two-slide example: `{"slides":[{"title1":"Home","title2":"Online"},
{"title1":"Energy","title2":"2.8 kW"}]}`.

## Location restriction and vehicle variables

The reference location is a configurable point per channel. Haversine distance
is calculated in meters. The boundary belongs to the inside area.

| Vehicle location | Disabled | Inside | Outside |
|---|---|---|---|
| Distance ≤ radius | Allow | Allow | Reject |
| Distance > radius | Allow | Reject | Allow |
| Missing/invalid GPS | Allow | Reject | Reject |

When location restriction is enabled, allow location sharing for that custom
channel in OpenCARWINGS. Invalid coordinates, non-finite values, missing pairs and
out-of-range coordinates are treated as unavailable. Numeric coordinate strings
are accepted and normalized. A GPS rejection does not execute the script or start
its cooldown. Dry-run checks the location restriction too, but never invokes a
script; a permitted dry-run reports the rounded distance when available.

Documented scalar request fields are exposed under `carwings`:

- `lat`, `lon`: normalized numeric coordinates, present only as a valid pair
- `lang`, `tz`, `distance_unit`, `temp_unit`
- `speed`, `direction`, `car_status`

Unknown fields and non-scalar values are ignored. There is no requirement to
change existing scripts; they can ignore this variable. Scripts invoked manually
outside the bridge should use a default for the variable if they need it:

```yaml
sequence:
  - variables:
      vehicle: "{{ carwings | default({}) }}"
  - variables:
      result:
        title1: Vehicle
        title2: "{{ vehicle.get('car_status', 'Unknown') }}"
        tts: "Vehicle status: {{ vehicle.get('car_status', 'unknown') }}."
  - stop: Return result
    response_variable: result
```

GPS fields are caller-supplied, not independently verified or signed. No accuracy
or fix timestamp is available in the documented protocol. Location restrictions
are operational guardrails, **not an independent authentication factor**. Do not
use GPS alone for physical access control. HA script traces may retain passed
variables; the bridge itself does not log coordinates or full payloads.

## Testing

Use a test-mode channel. In Windows cmd, replace `YOUR_URL` with its secret URL:

```bat
curl -i -X POST -H "Content-Type: application/json" -d "{}" "YOUR_URL"
curl -i -X POST -H "Content-Type: application/json" -d "{\"lat\":44.0,\"lon\":20.0}" "YOUR_URL"
curl -o icon.png "YOUR_URL?favicon=1"
```

Coordinates above are examples, not your reference location. For an inside test,
use the actual configured center; for outside, use a point beyond its radius.
When GPS is enabled, the first request should report location unavailable. The
second reports test mode or the location rejection depending on the configured
reference point and mode. The GET request never invokes a script.

## Security and limitations

- Treat each webhook URL as a revocable bearer credential. OpenCARWINGS necessarily
  knows it; protect it from logs, screenshots and sharing.
- The protocol does not distinguish manual selection from automatic retrieval or
  replay. Do not enable scripts that operate gates, doors or other hazardous
  equipment until you understand the retrieval behavior and have independent
  safety and access controls. An impulse-operated gate can stop or reverse on
  repeated commands; geofencing and cooldown alone cannot prevent that.
- Cooldown and in-flight protection are local to this running HA process. They
  are not durable replay protection. Cooldown should match across shared-group
  channels. Script errors and malformed responses are not retried by the bridge.
- Only POST can invoke a script. The documented `?favicon=1` GET returns the icon.
  Malformed JSON and bodies larger than 16 KiB are rejected; empty body is treated
  as an empty object. Successful slide responses use no-store.
- Keep the HA script's own interlocks and gate controller safety mechanisms.
- No actual HA/LEAF hardware validation of this release is included. Tests use
  HA doubles, plus actual PNG/JPEG decoding, encoding and numerical geofence checks.

## Development

`python -m unittest discover -s tests -v` (requires aiohttp and Pillow; configuration
logic tests use stubs for HA and voluptuous). HA itself supplies Pillow.

Protocol: https://opencarwings.viaaq.eu/static/docs/datachannels/custom-channel/
HA selectors: https://www.home-assistant.io/docs/blueprint/selectors/
