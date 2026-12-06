"""Channel runtime; no dependency on Home Assistant imports for unit tests."""
from html import escape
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


class Channel:
    def __init__(self, hass, settings, last_commands):
        self.hass = hass
        self.settings = settings
        self.last_commands = last_commands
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
