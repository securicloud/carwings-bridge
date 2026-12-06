"""Channel runtime; no dependency on Home Assistant imports for unit tests."""
from html import escape
from collections.abc import Mapping
import base64
import binascii
import math
import re
import json
import logging
import time
from aiohttp import web
from .const import COOLDOWN_SECONDS, UNKNOWN_STATES
from .icons import icon_from_settings
from .location import check_location, request_variables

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
                return web.Response(body=icon_from_settings(cfg),
                                    content_type="image/png",
                                    headers={"Cache-Control": "no-store"})
            return web.Response(status=405)
        if request.method != "POST":
            return web.Response(status=405)
        # Legacy channels cannot execute after upgrading. Edit to assign a script.
        self.count += 1
        name = cfg["name"]
        if cfg.get("kind") != "script":
            return slide(name, "Channel retired", "Configure a script in Home Assistant")
        try:
            # Bound reads even for chunked requests. Empty body is accepted for curl.
            body = bytearray()
            async for chunk in request.content.iter_chunked(4096):
                body.extend(chunk)
                if len(body) > 16384:
                    raise ValueError("Payload too large")
            payload = json.loads(body) if body else {}
            if not isinstance(payload, dict):
                raise ValueError("Expected object")
        except (ValueError, UnicodeError, RecursionError):
            return slide(name, "Invalid CARWINGS request", "Script not executed")
        vehicle = request_variables(payload)
        return await self._handle_script(hass, vehicle)

    async def _handle_script(self, hass, vehicle):
        cfg = self.settings
        name = cfg["name"]
        live = cfg.get("live_enabled", False)
        _LOGGER.info("Channel %s request #%d: script live=%s", name, self.count, live)
        rejection, distance = check_location(cfg, vehicle)
        if rejection:
            return slide(name, rejection, "Script not executed")
        if not live:
            detail = "Script not executed" if distance is None else f"Location permitted; distance {distance:.0f} m"
            return slide(name, f"Test only, request {self.count}", detail)
        entity = cfg.get("script_entity", "")
        domain, _, service = entity.partition(".")
        state = hass.states.get(entity)
        if (domain != "script" or not service or service in ("turn_on", "turn_off", "toggle", "reload") or state is None
                or state.state in UNKNOWN_STATES or not hass.services.has_service(domain, service)):
            return slide(name, "Script unavailable", "Not executed")
        # Related channels can share a cooldown group.
        key = cfg.get("cooldown_group") or entity
        now = time.monotonic()
        cooldown = cfg.get("cooldown_seconds", COOLDOWN_SECONDS)
        if key in self.in_flight:
            return slide(name, "Script already running", "Request suppressed")
        previous = self.last_commands.get(key)
        if previous is not None and now - previous < cooldown:
            return slide(name, "Script suppressed: cooldown", "Not executed")
        if not self.active:
            return slide(name, "Channel disabled", "Not executed")
        self.in_flight.add(key)
        self.last_commands[key] = now
        try:
            # Direct script call, not script.turn_on: wait for its actual response.
            result = await hass.services.async_call(
                domain, service, {"carwings": vehicle}, blocking=True, return_response=True)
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
