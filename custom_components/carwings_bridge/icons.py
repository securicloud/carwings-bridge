"""Generic channel icon and safe conversion of administrator-uploaded PNG/JPEG."""
import base64
import binascii
import io
from PIL import Image, ImageOps

MAX_UPLOAD = 5 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_ICON = 1800
SIZE = 30


def optimize_icon(data):
    if not data or len(data) > MAX_UPLOAD:
        raise ValueError("Image is too large or empty")
    with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as source:
        if source.width * source.height > MAX_PIXELS or getattr(source, "is_animated", False):
            raise ValueError("Unsupported image dimensions or animation")
        image = ImageOps.exif_transpose(source).convert("RGBA")
        image.thumbnail((SIZE, SIZE), Image.Resampling.LANCZOS)
        # Preserve aspect ratio; use a transparent square canvas.
        canvas = Image.new("RGBA", (SIZE, SIZE))
        canvas.paste(image, ((SIZE-image.width)//2, (SIZE-image.height)//2))
        for colors in (64, 32, 16, 8, 4):
            out = io.BytesIO()
            canvas.quantize(colors=colors, method=Image.Quantize.FASTOCTREE).save(out, format="PNG", optimize=True)
            if len(out.getvalue()) <= MAX_ICON:
                return out.getvalue()
    raise ValueError("Cannot fit icon into protocol limit")


def icon_from_settings(settings):
    try:
        encoded = settings.get("icon_data", "")
        if not isinstance(encoded, str) or len(encoded) > 2400:
            return DEFAULT_ICON
        data = base64.b64decode(encoded, validate=True)
        if 0 < len(data) <= MAX_ICON and data.startswith(b"\x89PNG\r\n\x1a\n") and data[16:24] == b"\x00\x00\x00\x1e\x00\x00\x00\x1e":
            return data
    except (ValueError, binascii.Error):
        pass
    return DEFAULT_ICON

DEFAULT_ICON = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAMAAAAM7l6QAAAAwFBMVEUZJjAAAAAQGyUZJS+u1/cYJS81SFU9UmFac4cnNkM5UVRDWWmM052UudSR2aQJERsXJS8ZJi9OZXdohJmbwN0AVVVifJF1k6qX5KgHDhsAAFWdw+AlOD1FaFlxjKdvqYOBpbWHtrIYJjAgLjhTfmhZhm1ilHZ+vpCExZoAAH8VKipWb4KJq8SFwKGoz+4AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB1b4nAAAAQHRSTlP+AP6T/7D/////////////K3P///8D/////wP/////////Qv///////wIM/////wAAAAAAAAAAAAAAAAAAAAAA3l7FHAAAAStJREFUeNp9k4mWgyAMRUExKoobOnWt2r2z/f/nDVRRrDrvqAe5hIQkIIxxiTclp5EcRLG5UhzhFy5xjDZlZk+Msj0qOM4QjqZfY9Q0EYnNZ+OEf0glmjnCprJNSJVWVZUSR9lbGnbJcVjmEDDesPD4zUbXYcfQEMCEARzigGcLeZAQDqBhsd9Cv+LlM67JAWybAlD1BS4DGLFLkvB16rAowsG/t8DjWZrLpRnC38TXtr39g6eUbuM5/Uv8ZSBtgbG2BnqeMAVRgBmjjvR+/mApS8XDfgK/J0xL6pkHvh/0x4PQsZNj7uo5D9vcz5tCRl5QMbwvS4LgHtyU62vwoG/1NlA9B16Px7AWzbTRi3orrnSSjWzuUQuX4pZkO9z6VJfItFYyT1jdsX39AV5JEMxUP17uAAAAAElFTkSuQmCC')
