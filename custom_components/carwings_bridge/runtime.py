"""Channel runtime; no dependency on Home Assistant imports for unit tests."""
from html import escape
from collections.abc import Mapping
import base64
import binascii
import math
import re
import logging
import time
from aiohttp import web
from .const import COOLDOWN_SECONDS, UNKNOWN_STATES
from .icons import ICONS

_LOGGER = logging.getLogger(__name__)


def slide(name, message, detail):
    return web.json_response([{
        "title1": name[:32], "title2": message[:128], "title3": detail[:64],
        "tts": escape(f"{message}. {detail}.", quote=False),
        "bell": False, "save": False,
    }], headers={"Cache-Control": "no-store"})


_TEXT_LIMITS = {"title1": 32, "title2": 128, "title3": 64,
                "onscreen": 1024, "tts": 4096}
_ALLOWED_FIELDS = set(_TEXT_LIMITS) | {"bell", "save", "map_point", "phone_number", "img_base64"}


def script_slides(result):
    """Validate a HA response mapping: one slide or {'slides': [one, two]}."""
    if not isinstance(result, Mapping):
        raise ValueError("Expected a response mapping")
    if "slides" in result:
        if set(result) != {"slides"}:
            raise ValueError("Unexpected response envelope keys")
        slides = result["slides"]
    else:
        slides = [result]
    if not isinstance(slides, list) or not 1 <= len(slides) <= 2:
        raise ValueError("Expected one or two slides")
    output = []
    for item in slides:
        if not isinstance(item, Mapping) or set(item) - _ALLOWED_FIELDS:
            raise ValueError("Unexpected slide fields")
        for key in ("title1", "title2"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError("Missing required slide title")
        clean = {}
        for key, limit in _TEXT_LIMITS.items():
            if key in item:
                value = item[key]
                if not isinstance(value, str) or len(value) > limit:
                    raise ValueError("Invalid slide text")
                clean[key] = value
        for key in ("bell", "save"):
            value = item.get(key, False)
            if type(value) is not bool:
                raise ValueError("Invalid slide flag")
            clean[key] = value
        if "map_point" in item:
            point = item["map_point"]
            if not isinstance(point, Mapping) or set(point) != {"lat", "lon"}:
                raise ValueError("Invalid map point")
            for key, limit in (("lat", 90), ("lon", 180)):
                val = point[key]
                if type(val) not in (int, float) or not -limit <= val <= limit or not math.isfinite(val):
                    raise ValueError("Invalid coordinate")
            clean["map_point"] = dict(point)
        if "phone_number" in item:
            value = item["phone_number"]
            if not isinstance(value, str) or not re.fullmatch(r"\+[1-9][0-9]{1,14}", value):
                raise ValueError("Invalid phone number")
            clean["phone_number"] = value
        if "img_base64" in item:
            value = item["img_base64"]
            # Apply the documented limit to the encoded field (conservative).
            if not isinstance(value, str) or len(value) > 15480:
                raise ValueError("Image payload too large")
            if value:
                try:
                    decoded = base64.b64decode(value, validate=True)
                except (ValueError, binascii.Error) as exc:
                    raise ValueError("Invalid base64 image") from exc
                if not (decoded.startswith(b"\x89PNG\r\n\x1a\n") or decoded.startswith(b"\xff\xd8\xff")):
                    raise ValueError("Unsupported image format")
            clean["img_base64"] = value
        output.append(clean)
    return output


class Channel:
    def __init__(self, hass, settings, last_commands, in_flight=None):
        self.hass = hass
        self.settings = settings
        self.last_commands = last_commands
        self.in_flight = in_flight if in_flight is not None else set()
        self.count = 0
        self.active = True

    async def handle(self, hass, webhook_id, request):
        if not self.active:
            return web.Response(status=404)
        cfg = self.settings
        if request.method == "GET":
            if request.query.get("favicon") == "1":
                return web.Response(body=ICONS[cfg.get("icon", "status")],
                                    content_type="image/png",
                                    headers={"Cache-Control": "no-store"})
            return web.Response(status=405)
        if request.method != "POST":
            return web.Response(status=405)
        # The incoming payload never controls which entity or action is used.
        self.count += 1
        name = cfg["name"]
        if cfg["kind"] == "script":
            return await self._handle_script(hass)
        entity = cfg["state_entity"]
        state = hass.states.get(entity)
        raw = state.state if state else "unknown"
        label = "Unknown" if raw in UNKNOWN_STATES else (
            cfg.get(f"label_{raw}") or raw
        ) if raw in ("on", "off") else raw
        detail = f"Status: {label}"
        live = cfg.get("live_enabled", False)
        _LOGGER.info("Channel %s request #%d: state=%s live=%s", name, self.count, raw, live)
        if cfg["kind"] == "status":
            return slide(name, label, f"Request {self.count}")
        if not live:
            return slide(name, f"Test only, request {self.count}", detail)
        if raw in UNKNOWN_STATES:
            return slide(name, "Command rejected: unknown state", detail)
        if raw != cfg["required_state"]:
            return slide(name, "Command not permitted in current state", detail)
        automation = cfg["automation"]
        if not automation.startswith("automation.") or not hass.states.is_state(automation, "on"):
            return slide(name, "Automation unavailable or disabled", detail)
        now = time.monotonic()
        previous = self.last_commands.get(entity)
        if entity in self.in_flight:
            return slide(name, "Command suppressed: script running", detail)
        if previous is not None and now - previous < COOLDOWN_SECONDS:
            return slide(name, "Command suppressed: cooldown", detail)
        # Reserve before awaiting: both open and close share the same cooldown.
        self.last_commands[entity] = now
        try:
            await hass.services.async_call("automation", "trigger", {
                "entity_id": automation, "skip_condition": False,
            }, blocking=False)
        except Exception as exc:
            _LOGGER.warning("Channel %s service call failed (%s)", name, type(exc).__name__)
            return slide(name, "Command failed", detail)
        return slide(name, "Command requested", detail)


    async def _handle_script(self, hass):
        cfg = self.settings
        name = cfg["name"]
        live = cfg.get("live_enabled", False)
        _LOGGER.info("Channel %s request #%d: script live=%s", name, self.count, live)
        if not live:
            return slide(name, f"Test only, request {self.count}", "Script not executed")
        entity = cfg.get("script_entity", "")
        domain, _, service = entity.partition(".")
        state = hass.states.get(entity)
        if (domain != "script" or not service or service == "turn_on" or state is None
                or state.state in UNKNOWN_STATES or not hass.services.has_service(domain, service)):
            return slide(name, "Script unavailable", "Not executed")
        # Group can match a legacy command's state entity for shared cooldown.
        key = cfg.get("cooldown_group") or entity
        now = time.monotonic()
        cooldown = cfg.get("cooldown_seconds", COOLDOWN_SECONDS)
        if key in self.in_flight:
            return slide(name, "Script already running", "Request suppressed")
        previous = self.last_commands.get(key)
        if previous is not None and now - previous < cooldown:
            return slide(name, "Script suppressed: cooldown", "Not executed")
        self.in_flight.add(key)
        self.last_commands[key] = now
        try:
            # Direct script call, not script.turn_on: wait for its actual response.
            result = await hass.services.async_call(
                domain, service, {}, blocking=True, return_response=True)
            try:
                slides = script_slides(result)
            except ValueError:
                _LOGGER.warning("Channel %s returned an invalid script response", name)
                return slide(name, "Invalid script response", "Action may have run")
            return web.json_response(slides, headers={"Cache-Control": "no-store"})
        except Exception as exc:
            _LOGGER.warning("Channel %s script call failed (%s)", name, type(exc).__name__)
            return slide(name, "Script failed", "Action may have run")
        finally:
            self.last_commands[key] = time.monotonic()
            self.in_flight.discard(key)
