"""Native UI: one independently revocable script channel per config entry."""
import base64
import logging
import re
import secrets
from urllib.parse import urlsplit
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.core import callback
from homeassistant.helpers import selector
from .const import DOMAIN
from .icons import MAX_UPLOAD, optimize_icon
from .location import MODES, validate_location

_LOGGER = logging.getLogger(__name__)


def channel_url(cfg):
    return f"{cfg['base_url']}/api/webhook/{cfg['token']}"


def default_location(hass):
    return {"latitude": hass.config.latitude, "longitude": hass.config.longitude, "radius": 200}


def schema(defaults, editing=False):
    def req(key, default=None):
        value = defaults.get(key, default)
        return vol.Required(key, default=value) if value is not None else vol.Required(key)

    fields = {}
    if not editing:
        fields[req("name")] = selector.TextSelector()
    fields[req("base_url")] = selector.TextSelector()
    fields[req("script_entity")] = selector.EntitySelector(selector.EntitySelectorConfig(domain="script"))
    fields[req("location_mode", "disabled")] = selector.SelectSelector(
        selector.SelectSelectorConfig(options=list(MODES), translation_key="location_mode"))
    fields[req("location")] = selector.LocationSelector(selector.LocationSelectorConfig(radius=True))
    fields[vol.Optional("cooldown_group", default=defaults.get("cooldown_group", ""))] = selector.TextSelector()
    fields[req("cooldown_seconds", 30)] = selector.NumberSelector(selector.NumberSelectorConfig(
        min=0, max=300, step=1, mode=selector.NumberSelectorMode.BOX))
    fields[vol.Optional("icon_file")] = selector.FileSelector(selector.FileSelectorConfig(accept=".png,.jpg,.jpeg"))
    if editing:
        fields[vol.Required("reset_icon", default=False)] = selector.BooleanSelector()
        fields[vol.Required("live_enabled", default=False)] = selector.BooleanSelector()
        fields[vol.Required("confirm_live", default=False)] = selector.BooleanSelector()
    return vol.Schema(fields)


def validate(values):
    cfg = dict(values)
    errors = {}
    base = cfg["base_url"].strip().rstrip("/")
    try:
        parsed = urlsplit(base)
        port = parsed.port
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.path or parsed.query or parsed.fragment
                or any(c.isspace() for c in base)):
            raise ValueError
    except ValueError:
        errors["base_url"] = "invalid_url"
    cfg["base_url"] = base
    if "name" in cfg:
        cfg["name"] = cfg["name"].strip()
        if not 1 <= len(cfg["name"]) <= 32:
            errors["name"] = "invalid_name"
    entity = cfg.get("script_entity", "")
    if not re.fullmatch(r"script\.[a-z0-9_]+", entity) or entity in ("script.turn_on", "script.turn_off", "script.toggle", "script.reload"):
        errors["script_entity"] = "invalid_script"
    cfg["cooldown_group"] = cfg.get("cooldown_group", "").strip()[:128]
    seconds = cfg.get("cooldown_seconds", 30)
    if type(seconds) not in (int, float) or not 0 <= seconds <= 300 or int(seconds) != seconds:
        errors["cooldown_seconds"] = "invalid_cooldown"
    else:
        cfg["cooldown_seconds"] = int(seconds)
    if cfg.get("location_mode") not in MODES:
        errors["location_mode"] = "invalid_location_mode"
    try:
        cfg["location"] = validate_location(cfg.get("location"))
    except ValueError:
        errors["location"] = "invalid_location"
    if cfg.get("live_enabled", False) and not cfg.get("confirm_live", False):
        errors["confirm_live"] = "confirm_required"
    if cfg.get("icon_file") and cfg.get("reset_icon"):
        errors["icon_file"] = "icon_conflict"
    cfg.pop("confirm_live", None)
    return cfg, errors


def _read_icon(hass, file_id):
    # HA owns the temporary file and cleans it up after this context exits.
    # Accept only opaque IDs; never pass a client-supplied filesystem path.
    if not isinstance(file_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", file_id):
        raise ValueError("Invalid upload ID")
    with process_uploaded_file(hass, file_id) as path:
        with path.open("rb") as handle:
            content = handle.read(MAX_UPLOAD + 1)
        return base64.b64encode(optimize_icon(content)).decode("ascii")


async def prepare(hass, values, existing=None):
    cfg, errors = validate(values)
    if errors:
        return cfg, errors
    if hass.states.get(cfg["script_entity"]) is None:
        return cfg, {"script_entity": "invalid_script"}
    upload = cfg.pop("icon_file", None)
    reset = cfg.pop("reset_icon", False)
    cfg["icon_data"] = "" if reset else (existing or {}).get("icon_data", "")
    if upload:
        try:
            cfg["icon_data"] = await hass.async_add_executor_job(_read_icon, hass, upload)
        except Exception as exc:
            _LOGGER.warning("Channel icon upload failed (%s)", type(exc).__name__)
            return cfg, {"icon_file": "invalid_icon"}
    cfg["kind"] = "script"
    return cfg, {}


class CarwingsConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ChannelOptions()

    async def async_step_user(self, user_input=None):
        existing = self.hass.config_entries.async_entries(DOMAIN)
        default_base = (existing[-1].options.get("base_url", existing[-1].data["base_url"])
                        if existing else self.hass.config.external_url)
        defaults = {"base_url": default_base or "", "location": default_location(self.hass)}
        errors = {}
        if user_input is not None:
            cfg, errors = await prepare(self.hass, user_input)
            if not errors:
                self._pending = {**cfg, "token": secrets.token_hex(32), "live_enabled": False}
                return await self.async_step_url()
            defaults.update(user_input)
        return self.async_show_form(step_id="user", data_schema=schema(defaults), errors=errors)

    async def async_step_url(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title=self._pending["name"], data=self._pending)
        return self.async_show_form(step_id="url", data_schema=vol.Schema({}),
                                    description_placeholders={"url": channel_url(self._pending)})


class ChannelOptions(config_entries.OptionsFlow):
    def current(self):
        return {**self.config_entry.data, **self.config_entry.options}

    async def async_step_init(self, user_input=None):
        return self.async_show_menu(step_id="init", menu_options=["show_url", "edit", "rotate"])

    async def async_step_show_url(self, user_input=None):
        if user_input is not None:
            return self.async_abort(reason="url_shown")
        return self.async_show_form(step_id="show_url", data_schema=vol.Schema({}),
                                    description_placeholders={"url": channel_url(self.current())})

    async def async_step_edit(self, user_input=None):
        current = self.current()
        mode = ("RETIRED — choose a script" if current.get("kind") != "script" else
                "LIVE" if current.get("live_enabled") else "TEST")
        current.setdefault("location", default_location(self.hass))
        errors = {}
        if user_input is not None:
            cfg, errors = await prepare(self.hass, user_input, current)
            if not errors:
                # Legacy entries can be reassigned, but never armed in the same edit.
                if current.get("kind") != "script":
                    cfg["live_enabled"] = False
                # Keep the effective token even if it was previously rotated in options.
                return self.async_create_entry(title="", data={**cfg, "token": current["token"]})
            current.update(user_input)
        return self.async_show_form(step_id="edit", data_schema=schema(current, editing=True),
                                    errors=errors, description_placeholders={"mode": mode})

    async def async_step_rotate(self, user_input=None):
        if user_input is not None:
            self._new_options = {**self.config_entry.options, "token": secrets.token_hex(32), "live_enabled": False}
            return await self.async_step_rotated_url()
        return self.async_show_form(step_id="rotate", data_schema=vol.Schema({}))

    async def async_step_rotated_url(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=self._new_options)
        cfg = {**self.config_entry.data, **self._new_options}
        return self.async_show_form(step_id="rotated_url", data_schema=vol.Schema({}),
                                    description_placeholders={"url": channel_url(cfg)})
