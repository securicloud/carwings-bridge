"""Native UI: one config entry per independently revocable channel."""
import secrets
from urllib.parse import urlsplit
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from .const import DOMAIN, UNKNOWN_STATES


def channel_url(cfg):
    return f"{cfg['base_url']}/api/webhook/{cfg['token']}"


def schema(kind, defaults, editing=False, converting=False):
    def req(key, default=None):
        value = defaults.get(key, default)
        return vol.Required(key, default=value) if value is not None else vol.Required(key)

    def opt(key, default=""):
        return vol.Optional(key, default=defaults.get(key, default))

    fields = {}
    if not editing:
        fields[req("name")] = selector.TextSelector()
    fields[req("base_url")] = selector.TextSelector()
    if kind == "script":
        fields[req("script_entity")] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="script"))
        fields[opt("cooldown_group")] = selector.TextSelector()
        fields[req("cooldown_seconds", 30)] = selector.NumberSelector(
            selector.NumberSelectorConfig(min=0, max=300, step=1,
                                          mode=selector.NumberSelectorMode.BOX))
    else:
        fields[req("state_entity")] = selector.EntitySelector()
        fields[opt("label_on")] = selector.TextSelector()
        fields[opt("label_off")] = selector.TextSelector()
    fields[req("icon", "status")] = selector.SelectSelector(
        selector.SelectSelectorConfig(options=["open", "close", "status"], translation_key="icon"))
    if kind == "command":
        fields[req("automation")] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="automation"))
        fields[req("required_state", "off")] = selector.TextSelector()
    if editing and not converting and kind in ("command", "script"):
        # Editing an executable channel disarms it unless explicitly re-enabled.
        fields[vol.Required("live_enabled", default=False)] = selector.BooleanSelector()
        fields[vol.Required("confirm_live", default=False)] = selector.BooleanSelector()
    return vol.Schema(fields)


def validate(values, kind):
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
    for key in ("label_on", "label_off"):
        cfg[key] = cfg.get(key, "").strip()[:64]
    if kind == "command":
        if not cfg.get("automation", "").startswith("automation."):
            errors["automation"] = "invalid_automation"
        cfg["required_state"] = cfg["required_state"].strip()
        if not cfg["required_state"] or cfg["required_state"] in UNKNOWN_STATES:
            errors["required_state"] = "invalid_state"
    if kind == "script":
        entity = cfg.get("script_entity", "")
        if not entity.startswith("script.") or entity == "script.turn_on" or not entity[7:]:
            errors["script_entity"] = "invalid_script"
        cfg["cooldown_group"] = cfg.get("cooldown_group", "").strip()[:128]
        seconds = cfg.get("cooldown_seconds", 30)
        if type(seconds) not in (int, float) or not 0 <= seconds <= 300 or int(seconds) != seconds:
            errors["cooldown_seconds"] = "invalid_cooldown"
        else:
            cfg["cooldown_seconds"] = int(seconds)
    if kind in ("command", "script") and cfg.get("live_enabled", False) and not cfg.get("confirm_live", False):
        errors["confirm_live"] = "confirm_required"
    cfg.pop("confirm_live", None)
    return cfg, errors


class CarwingsConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ChannelOptions()

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=["status", "command", "script"])

    async def async_step_status(self, user_input=None):
        return await self._channel("status", user_input)

    async def async_step_command(self, user_input=None):
        return await self._channel("command", user_input)

    async def async_step_script(self, user_input=None):
        return await self._channel("script", user_input)

    async def _channel(self, kind, user_input):
        existing = self.hass.config_entries.async_entries(DOMAIN)
        default_base = (existing[-1].options.get("base_url", existing[-1].data["base_url"])
                        if existing else self.hass.config.external_url)
        defaults = {"base_url": default_base or "", "icon": "status"}
        errors = {}
        if user_input is not None:
            cfg, errors = validate(user_input, kind)
            if not errors:
                self._pending = {**cfg, "kind": kind, "token": secrets.token_hex(32),
                                 "live_enabled": False}
                return await self.async_step_url()
            defaults.update(user_input)
        return self.async_show_form(step_id=kind, data_schema=schema(kind, defaults), errors=errors)

    async def async_step_url(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title=self._pending["name"], data=self._pending)
        return self.async_show_form(step_id="url", data_schema=vol.Schema({}),
                                    description_placeholders={"url": channel_url(self._pending)})


class ChannelOptions(config_entries.OptionsFlow):
    def current(self):
        return {**self.config_entry.data, **self.config_entry.options}

    async def async_step_init(self, user_input=None):
        menu = ["show_url", "edit", "rotate"]
        if self.current()["kind"] != "script":
            menu.append("convert")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_convert(self, user_input=None):
        current = self.current()
        errors = {}
        if user_input is not None:
            cfg, errors = validate(user_input, "script")
            if not errors:
                # Keep the original name and token, but always disarm conversion.
                return self.async_create_entry(title="", data={
                    **self.config_entry.options, **cfg, "kind": "script", "live_enabled": False,
                })
            current.update(user_input)
        return self.async_show_form(step_id="convert", data_schema=schema(
            "script", current, editing=True, converting=True), errors=errors)

    async def async_step_show_url(self, user_input=None):
        if user_input is not None:
            return self.async_abort(reason="url_shown")
        return self.async_show_form(step_id="show_url", data_schema=vol.Schema({}),
                                    description_placeholders={"url": channel_url(self.current())})

    async def async_step_edit(self, user_input=None):
        current = self.current()
        kind = current["kind"]
        errors = {}
        if user_input is not None:
            cfg, errors = validate(user_input, kind)
            if not errors:
                return self.async_create_entry(title="", data={**self.config_entry.options, **cfg})
            current.update(user_input)
        return self.async_show_form(step_id="edit", data_schema=schema(kind, current, editing=True),
                                    errors=errors, description_placeholders={
                                        "mode": "LIVE" if self.current().get("live_enabled") else "TEST / READ-ONLY"
                                    })

    async def async_step_rotate(self, user_input=None):
        if user_input is not None:
            self._new_options = {**self.config_entry.options, "token": secrets.token_hex(32),
                                 "live_enabled": False}
            return await self.async_step_rotated_url()
        return self.async_show_form(step_id="rotate", data_schema=vol.Schema({}))

    async def async_step_rotated_url(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=self._new_options)
        cfg = {**self.config_entry.data, **self._new_options}
        return self.async_show_form(step_id="rotated_url", data_schema=vol.Schema({}),
                                    description_placeholders={"url": channel_url(cfg)})
