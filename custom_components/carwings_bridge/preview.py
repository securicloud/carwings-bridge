"""Short-lived image-only preview capabilities for the native HA options flow."""
import secrets
import time
from aiohttp import web
from .const import DOMAIN
from .icons import icon_from_settings

PREVIEW_TTL = 600
MAX_PREVIEWS = 64
PATH = '/api/carwings_bridge/icon_preview/'


def preview_details(hass, settings):
    image = icon_from_settings(settings)
    # Empty or invalid custom data falls back to the default image.
    custom = bool(settings.get('icon_data')) and image is not icon_from_settings({})
    cache = hass.data.setdefault(DOMAIN, {}).setdefault('icon_previews', {})
    now = time.monotonic()
    for key, (expires, _) in list(cache.items()):
        if expires <= now:
            cache.pop(key, None)
    while len(cache) >= MAX_PREVIEWS:
        cache.pop(next(iter(cache)))
    key = secrets.token_urlsafe(24)
    cache[key] = (now + PREVIEW_TTL, image)
    return {'preview_url': PATH + key, 'icon_status': 'Custom icon' if custom else 'Default icon',
            'icon_size': str(len(image))}


def get_preview(hass, key):
    cache = hass.data.get(DOMAIN, {}).get('icon_previews', {})
    item = cache.get(key)
    if not item:
        return None
    if item[0] <= time.monotonic():
        cache.pop(key, None)
        return None
    return item[1]


def register_preview(hass):
    from homeassistant.components.http import HomeAssistantView

    class IconPreviewView(HomeAssistantView):
        url = PATH + '{key}'
        name = 'api:carwings_bridge:icon_preview'
        # Browsers cannot attach HA's bearer token to Markdown image requests.
        # The random short-lived capability authorizes only an immutable PNG.
        requires_auth = False

        async def get(self, request, key):
            image = get_preview(hass, key)
            if image is None:
                raise web.HTTPNotFound()
            return web.Response(body=image, content_type='image/png', headers={
                'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
                'Referrer-Policy': 'no-referrer'})

    hass.http.register_view(IconPreviewView())
