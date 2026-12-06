"""OpenCARWINGS channel integration."""
from homeassistant.components import webhook
from homeassistant.helpers import config_validation as cv
from .const import DOMAIN
from .runtime import Channel
from .preview import register_preview

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass, config):
    hass.data.setdefault(DOMAIN, {"channels": {}, "last_commands": {}, "in_flight": set()})
    register_preview(hass)
    return True


async def async_setup_entry(hass, entry):
    data = hass.data.setdefault(DOMAIN, {"channels": {}, "last_commands": {}, "in_flight": set()})
    settings = {**entry.data, **entry.options}
    channel = Channel(hass, settings, data["last_commands"], data.setdefault("in_flight", set()))
    token = settings["token"]
    webhook.async_register(hass, DOMAIN, settings["name"], token, channel.handle,
                           local_only=False, allowed_methods=("GET", "POST"))
    data["channels"][entry.entry_id] = (token, channel)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    token, channel = hass.data[DOMAIN]["channels"].pop(entry.entry_id)
    channel.active = False
    webhook.async_unregister(hass, token)
    return True
