# CARWINGS Bridge for Home Assistant

Experimental v0.3.0 — expose HA entity states, automations and response-returning scripts as OpenCARWINGS custom data channels. No separate application server, HA API token, or YAML configuration for the bridge. Requires an externally reachable HTTPS Home Assistant origin.

## What's new in 0.3.0

- Generic script channels: call the selected HA script directly and return its response as one or two OpenCARWINGS slides.
- Existing status and automation channels continue to work. Existing entries retain their configuration and tokens; no config-entry migration is required.
- Convert an existing status or automation channel to a script via Configure > Convert to script (keep URL). Conversion preserves its name and token, and always disarms execution. Keep the base URL unchanged to preserve the full URL. This is a one-way conversion in the UI.
- Optional shared cooldown group for related script channels. Default cooldown 30 seconds; adjustable 0–300 seconds. Concurrent requests in the same group are suppressed while a script is awaiting its result.
- Smaller 30 × 30 pixel favicons (all below 1,800 bytes). The vehicle or OpenCARWINGS may cache older icons; refresh/re-register the channel if necessary. Actual appearance needs a vehicle test.
- No slide images are generated automatically. Text/TTS responses remain small for 2G. Scripts can optionally supply their own images.

## Install or update using HACS

Repository: https://github.com/securicloud/carwings-bridge

For new installs: HACS > Custom repositories > add the repository with category Integration, then download CARWINGS Bridge. Restart Home Assistant. Navigate to Settings > Devices & services > Add integration > CARWINGS Bridge. Add an entry per channel.

For updates: download v0.3.0 in HACS after it has been published (or redownload the updated default branch), then restart HA. Back up HA first. Existing v0.2.0 entries remain active in their previous modes; if any were live, disarm them before testing. Do not delete or recreate entries simply to upgrade.

To publish this source package, extract it and commit the files to the root of the repository, preserving directory structure. Create a release/tag `v0.3.0` if using GitHub releases. No real tokens, personal HA URLs or entity IDs belong in the repository. The archive is the source tree, not a HACS installable add-on. No license has been selected on your behalf.

If upgrading from v0.1, remove the old `carwings_bridge:` YAML configuration; v0.1 tokens are not migrated.

## Script channels

1. Create a script in HA that returns a mapping through `stop` and `response_variable`.
2. Test its response in Developer tools > Actions, by calling the individual `script.<name>` service directly. Do not run a physical action unless safe to do so.
3. Add CARWINGS Bridge > Execute script (test mode), or select Convert to script on an existing channel. Enter name (for a new entry), external HTTPS HA origin, script, icon and optional cooldown settings.
4. Copy the generated URL into OpenCARWINGS and finish the flow. For conversions, reuse the existing URL.
5. In test mode, POST requests only increment a counter and return a test slide; the script is never invoked. Verify retrieval behavior before enabling any executable channel. Configure > Edit requires explicit live enablement and risk confirmation, even for read-only scripts.

### Response contract

Example read-only script (replace the sensor with your own):

```yaml
alias: Example status
mode: parallel
sequence:
  - variables:
      result:
        title1: Gate status
        title2: "{{ states('binary_sensor.example_gate') }}"
        tts: "Gate contact is {{ states('binary_sensor.example_gate') }}."
  - stop: Return result
    response_variable: result
```

A script can return a single dictionary with `title1` and `title2` (required nonempty strings). Optional keys are `title3`, `onscreen`, `tts`, `map_point`, `phone_number`, `img_base64`, `bell`, and `save`. The bridge defaults `bell` and `save` to false when omitted. It preserves script-provided speech verbatim (including TTS XML) and does not append a request counter to successful script responses.

For two slides, return a mapping with one key, `slides`, containing a list of one or two slide mappings. The bridge removes the envelope and returns the list as protocol JSON. Unknown fields, missing required titles, invalid types and over-limit content are rejected. Text limits: title1 32, title2 128, title3 64, onscreen 1024 characters, plus a bridge-specific 4096-character TTS cap. Images must be base64 with a JPEG or PNG signature, and the encoded field must be at most 15,480 characters (conservative interpretation of the protocol limit). The bridge does not decode or re-encode images beyond checking base64 and the file signature. Keep scripts quick and responses small. No caller-supplied parameters are passed to scripts.

The script is called using `hass.services.async_call('script', name, {}, blocking=True, return_response=True)`. Use an individual script, not `script.turn_on`. If the action fails or the script returns no usable mapping, the bridge reports an error and never retries the call itself. An invalid response does NOT mean the script's physical actions did not happen. There is no integration-imposed script timeout; use short scripts, avoid waiting for gate travel, and note HA/server/network timeouts can still occur.

## Legacy channels

Read entity status and Trigger automation are still supported. Select a status entity, optional on/off labels and, for automations, a required raw state. The original 30-second per-status-entity cooldown and `skip_condition: false` are retained. Status channels remain read-only without live confirmation. Configuration is one entry per channel. Configure > Show channel URL retrieves the secret URL; Replace secret URL revokes the old token and disarms executable channels when saved.

## Safety and testing

All new command/script entries are test-only. A GET can return the favicon (`?favicon=1`) but never runs an action. POST executes only the action configured in HA; request bodies and location are ignored. Request counters reset on reload/restart. Test repeat selection, playback, automatic retrieval, ignition cycles, reconnects, registration and retries using test mode and HA logs at INFO level. Do not enable physical movement if unsolicited retrieval cannot be ruled out to your satisfaction.

**OpenCARWINGS does not supply a signed vehicle identity, invocation ID or manual-selection flag. Anyone with the secret URL, including the OpenCARWINGS server, can invoke a valid POST. Cooldown and state conditions cannot guarantee protection from automatic retrieval or replay.** HA also cautions against using webhooks for security-sensitive devices. Keep physical safety interlocks, obstruction detection, secure remote-closing procedures, and the existing HA controls. A single closed-position sensor only confirms the fully closed state, not a fully opened gate or direction of travel. The bridge does not verify physical movement.

Related scripts should use the same cooldown group AND cooldown duration. Blank group defaults to the script entity ID. A group matching a legacy command's status entity shares its timestamp, but legacy commands are nonblocking and their in-flight execution is not tracked. Prefer migrating all related commands together. A read-only script can use a separate group and zero cooldown. In-flight protection applies only to requests handled by the bridge, not other HA callers. Cooldown is measured from script completion (including error); it is not persistent across HA restarts and is not a replay guarantee. Zero disables the timed cooldown, not in-flight protection. If a request is cancelled externally, the actual HA action may continue. Keep scripts safe independently of the bridge.

Use HTTPS, keep URLs secret like passwords, and trust the OpenCARWINGS and remote access infrastructure. HA/proxy access logs may contain tokens. Unregistered webhooks may return an empty HTTP 200 (HA behavior); check the JSON response rather than HTTP status alone.

## Development

Run `python -m unittest discover -s tests -v` with aiohttp installed. The suite uses fake HA service/state objects, not a real HA instance. Config flow and upgrade behavior still need a live HA test. Minimum HA version in hacs.json remains the unverified 2025.12 target; v0.2.0 was user-tested on HA 2026.5.4. v0.3.0 has not yet been tested on that version or a vehicle.

Protocol: https://opencarwings.viaaq.eu/static/docs/datachannels/custom-channel/

HA script responses: https://www.home-assistant.io/docs/script/
