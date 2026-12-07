# CARWINGS Bridge

[![Open in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=securicloud&repository=carwings-bridge&category=integration)

A Home Assistant custom integration that exposes a configured HA script as an
[OpenCARWINGS custom data channel](https://opencarwings.viaaq.eu/static/docs/datachannels/custom-channel/).
No extra server, HA access token, YAML integration configuration or custom frontend
is required. Your HA instance must be reachable over public HTTPS (for example,
through Securicloud). The configured script owns all application-specific logic.

## Architecture

```text
LEAF head unit → OpenCARWINGS → public HTTPS → Home Assistant
                                                  ↓
                                           CARWINGS Bridge
                                                  ↓
                                               HA script
```

The response follows the reverse path. The integration is a generic transport
adapter: scripts decide what to read or control and what to return. A reverse
proxy or tunnel such as Securicloud can expose the existing HA HTTP server;
no separate application gateway is needed. Monitoring and control use the same
script interface.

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
remove your existing script entries. Refresh the browser after the restart if old translations are displayed.
Changes to the integration do not require recreating existing custom channels.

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

Copy the generated secret URL into an OpenCARWINGS **Custom** data channel.
Submit the URL screen in HA to finish creating the channel. After adding or
changing a custom channel in OpenCARWINGS, use the head unit’s menu option to
refresh Custom channels. Add the channel to Favorites for convenient access.
All new channels start in test mode, including read-only scripts. In Configure → Edit script / execution / cooldown, select both execution and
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
`title1`, `title2`, `title3`, `onscreen`, `tts`, `bell`, `save`,
`map_point`, `phone_number`, and `img_base64`. Both `title1` and `title2` must
be non-empty strings. `bell` and `save` default to `false`, but scripts can
explicitly override them. Text limits and payload structure are checked, and
malformed responses are not retried.
A malformed response does not prove the script's actions did not run.

Two-slide example: `{"slides":[{"title1":"Home","title2":"Online"},
{"title1":"Energy","title2":"2.8 kW"}]}`.

## Graphical and spoken responses

### ZE0 image display: use `save: true`

**Confirmed on a 2011 European Nissan LEAF (ZE0):** a slide containing
`img_base64` was not displayed with `save: false`. With `save: true`, the image
was displayed correctly. The spoken response worked independently of the image.
This is observed head-unit behaviour, not a universal requirement established
for every CARWINGS model.

Set `bell: false` to suppress the announcement chime while retaining the spoken
`tts` message. For graphical channels, the recommended starting point is therefore
`save: true` and `bell: false`. For text-only channels, `save: false` remains a
reasonable default. Whether saved graphical responses accumulate in the head
unit's information history has not been tested.

A graphical response uses the same script response contract, with the additional
`img_base64` field containing the encoded image. See the
[worked example](#use-case-example-remote-gate-control) for a complete,
read-only script with a real PNG that can be tested as-is.

### Keep images small on 2G

The image replaces the map in the left-hand playback area (approximately two
thirds of the screen on the tested ZE0). It does not change the head unit's
navigation flow. For status displays, use a solid background, high-contrast
symbols and large text. Avoid photographs, gradients and unnecessary colors.

A resolution of 480 × 320 pixels with a two-color indexed PNG worked well in
field testing. This is a tested image size, not a mandatory protocol resolution.
The bridge limits the encoded `img_base64` field to 15,480 characters and
accepts PNG/JPEG signatures. It does not resize or optimize slide images.
Use raw Base64 without a `data:image/png;base64,` prefix, spaces or line breaks.
For example, generate a YAML field from an already optimized image:

```bash
python -c "import base64; print('img_base64: ' + base64.b64encode(open('status.png', 'rb').read()).decode('ascii'))"
```

Keep image selection in the HA script. No additional image lookup service,
image key, or integration change is needed.

## Channel icons

Channel icons (favicons) are separate from slide images. In the initial ZE0
field test a 64 × 64 channel icon was oversized and overlapped the neighboring
Favorites row. The integration now fits channel icons into a 30 × 30 canvas and
limits them to 1,800 bytes. Open the channel URL with `?favicon=1` appended to
inspect the served icon; the GET request does not invoke the script.

After replacing an icon in HA, make or refresh the corresponding custom-channel
configuration in OpenCARWINGS as needed. Then use the head unit’s menu option
to **refresh Custom channels** so it receives the updated channel information.
This refresh step is required after changes in OpenCARWINGS on the tested ZE0;
the head unit does not independently cache stale icons once the channel list
has been refreshed. Recreating the favorite is not required for the normal
refresh workflow.

## Field observations and troubleshooting

### Original ZE0 head-unit behaviour

Testing on a 2011 LEAF with a working 2G connection confirmed that a custom
channel can retrieve live HA state and announce it by speech. Structured HA
script responses were also tested with `curl`, and graphical status
images were subsequently confirmed working in the car.

Selecting a favorite returns the head unit to the navigation map while it
connects and retrieves information. Once the response arrives, the playback
screen occupies the map area and has its own controls. Without a slide image,
the map remains visible. With an image and `save: true`, the image occupies the
left playback area. The user must leave playback to return to Favorites.
The built-in OpenCARWINGS Info channel exhibits a similar navigation sequence.
There is no documented custom-channel field for returning automatically to the
Favorites list. The integration does not attempt to override that flow.

### Latency

In the tested installation, a complete channel request took approximately
**11 seconds**, of which approximately **7 seconds** were spent in the head
unit's `Connecting` phase. Consecutive requests did not noticeably reduce the
time. These are approximate end-to-end observations, not benchmark results.
The exact cause of the connection delay has not been established; the display
label does not identify which networking or protocol operations are occurring.

Small slide images limit transfer overhead, but they cannot eliminate time
spent connecting. The physical action, if any, may already have occurred before
playback starts. A proxy/request-arrival timestamp and HA script timing can help
separate server-side processing from vehicle/network delays. The observed delay
is worth accounting for when assessing suitability for time-sensitive control.

### HA configuration interface

- If the native location selector shows `API KEY REQUIRED` on CARTO map tiles,
  the problem is in the HA frontend/map provider rather than the bridge's
  geofence calculation. This occurred on HA Core 2026.5.4. Enter coordinates
  and radius manually or update HA to a version with a working map provider.
  The integration uses the native selector and does not require a separate
  map API key. A post-upgrade map test has not been reported yet.
- If the Add service dialog shows blank or old labels after an update, restart
  HA, reload the browser (Ctrl+F5), and check the installed translation files
  if necessary. This occurred during the v0.3.0 upgrade; cached translations
  were suspected, not independently confirmed.
- If a replacement channel icon appears unchanged in the car, inspect the
  current stored image through Manage channel icon or `?favicon=1`. Check
  the custom-channel configuration in OpenCARWINGS, then use the head unit’s
  Refresh Custom channels menu option. See [Channel icons](#channel-icons).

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

Start with a test-mode channel. In Windows cmd, replace `YOUR_URL` with its secret URL:

```bat
curl -i -X POST -H "Content-Type: application/json" -d "{}" "YOUR_URL"
curl -i -X POST -H "Content-Type: application/json" -d "{\"lat\":44.0,\"lon\":20.0}" "YOUR_URL"
curl -o icon.png "YOUR_URL?favicon=1"
```

Coordinates above are examples, not your reference location. For an inside test,
use the actual configured center; for outside, use a point beyond its radius.
When GPS is enabled, the first request should report location unavailable. The
second reports test mode or the location rejection depending on the configured
reference point and mode. The GET request never invokes a script. To verify the
actual script response (including `img_base64`, `save` and `bell`), use a reviewed,
read-only script with execution enabled and a cooldown of zero. Confirm the
returned JSON and then test the channel from the vehicle. A successful curl
request does not establish that the head unit renders the slide correctly.

## Security and limitations

- Treat each webhook URL as a revocable bearer credential. OpenCARWINGS necessarily
  knows it; protect it from logs, screenshots and sharing.
- The protocol does not distinguish manual selection from automatic retrieval or
  replay. Do not enable scripts that operate physical access systems or other
  hazardous equipment until you understand the retrieval behavior and have
  independent safety and access controls. Geofencing and cooldown alone are
  not sufficient to prevent unintended operation.
- Cooldown and in-flight protection are local to this running HA process. They
  are not durable replay protection. Cooldown should match across shared-group
  channels. Script errors and malformed responses are not retried by the bridge.
- Only POST can invoke a script. The documented `?favicon=1` GET returns the icon.
  Malformed JSON and bodies larger than 16 KiB are rejected; empty body is treated
  as an empty object. Successful slide responses use no-store.
- Preserve application-specific interlocks in HA scripts and the controlled
  equipment’s independent physical safety mechanisms.
- Automated tests use HA doubles, plus actual PNG/JPEG decoding, encoding and
  numerical geofence checks. The field observations above are from one 2011
  European ZE0 installation, with HA Core 2026.5.4 reported earlier in testing.
  They are not comprehensive hardware validation of every v0.4.1 feature,
  HA version or LEAF model. In particular, automatic retrieval/replay behaviour
  and actual vehicle GPS delivery/geofence operation have not been established
  by the reported in-car tests.

## Use case example: Remote gate control

This is an optional application of the generic script interface, not a feature
that needs to be configured to use CARWINGS Bridge. The integration contains
no gate-specific logic or assets.

### Application logic

A gate with a single closed-position reed switch illustrates why the bridge
leaves the decision-making and response generation to scripts. In the tested
installation, opening and closing use the same physical impulse command.
A closed contact confirms the gate is fully closed; the opposite state does
not distinguish fully open, partly open, moving or stopped.

The application uses three scripts/channels: Open, Close and Status. Each can
return its own spoken feedback and static image through the normal response
contract. An illustrative image selection policy is:

| Channel | Fully closed | Not fully closed (`Opened`) |
|---|---|---|
| Open | Send impulse; Moving | No impulse; Opened |
| Close | No impulse; Closed | Send impulse; Moving |
| Status | Closed | Opened |

`Opened` here includes a partially opened gate. `Moving` is the intended
command feedback, not proof of motion or direction. A repeated impulse may stop
or reverse the gate. If the sensor is unknown or unavailable, reject movement
and return Unavailable. A status response must not infer motion from the reed
switch alone.

Keep conditions in the scripts, return the result using `stop` / `response_variable`,
and use the script's actual return value rather than guessing the outcome in the
bridge. Related command channels can share a cooldown group, but independent
interlocks and physical safety mechanisms remain essential. A read-only status
script can use a separate group or no group and a zero timed cooldown.

### Example status images

Four static gate images were successfully used in testing. They were prepared
as 480 × 320 pixel indexed PNGs with two colors each:

| Example image | PNG bytes | Base64 characters |
|---|---:|---:|
| Closed | 614 | 820 |
| Opened | 1,102 | 1,472 |
| Moving | 1,179 | 1,572 |
| Unavailable | 916 | 1,224 |

### Read-only graphical demonstration

The following is a complete, read-only demo script. Its gate image and text are
static demonstration data, not a measurement of an actual gate. The included
Base64 value is a real optimized PNG, so the example can be tested as-is:

```yaml
alias: CARWINGS image demo
mode: parallel
sequence:
  - variables:
      result:
        title1: Image demo
        title2: Closed
        tts: Image test. Closed.
        save: true
        bell: false
        img_base64: "iVBORw0KGgoAAAANSUhEUgAAAeAAAAFAAQMAAABeBj04AAAABlBMVEURHCSi3LDbvZqKAAACG0lEQVR42u3bQY6bMBgF4GdAgUWlYTmLquEIc4NwlN6kHI0j9AhezpJUXTAjh9dFCJARyfxAVVXRe4s4C744dmziX0oARVEURVGUj9l7+7Wu659EW3oUFhYW/n8wjam29FxuwcUMTq04f6CP6uicSz5/yLS2hYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYX/Lk7Gp08EgM8fjo8zYcFKfs7gzorrGcxNH5WzGqeNIfxvsKIoiqIoyiMm7o/taQdgH5bhPZs0ADiwBsgmJkNMYyFAhjQAIBvEI24th7hLERADX6ZVxM6Co7H6iJDdLUGimyVLBrjJD72nJdFtnPV95MxQ4W3suzDg/NRf9v4OFK9vAF0CJlfv4hYuAl4BoGiJEv7S4akyHZnbvqxsUJ2bfsiZAZf91eWHYXpTz35or+a3SRaf9IvJaAy4mrQ5vi6sMeqh9UA8DDVES9+2xzfAMaysbly1ujRqgO+rcYuZVWnFAchW49OmcjDHeVetwkcki3ouh7bAZL6SbuHybGaXtH2RhPH2ZMHF0JbzL3MH1/m4P/zkbvBi6jnrJzhHhefJPLYG7JMz8ZlDnSIJlw3SGHATwyNmwG4HwD8Djt3478z7ScmQkuGJJA5kG5NdTNLyjRHGDcWre1dpwN34It30vk3LbHPcUL+nd+JfpkEf2KRkwIE1UhL9mKvlZ5IfrQ5piqIoiqI8cv4AV8zamb9OWTIAAAAASUVORK5CYII="
  - stop: Return result
    response_variable: result
```

Test the script itself in **Developer tools → Actions**, invoking its individual
`script.<entity_name>` action. To see its actual response in the car, configure
it as a read-only channel, use a cooldown of zero if desired, and enable execution
after reviewing the script. Bridge test mode does not call the script and cannot
show its returned image.

## Development

`python -m unittest discover -s tests -v` (requires aiohttp and Pillow; configuration
logic tests use stubs for HA and voluptuous). HA itself supplies Pillow.

Protocol: https://opencarwings.viaaq.eu/static/docs/datachannels/custom-channel/
HA selectors: https://www.home-assistant.io/docs/blueprint/selectors/
