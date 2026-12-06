"""Validate untrusted vehicle coordinates and evaluate a circular geofence."""
import math
from collections.abc import Mapping

MODES = ("disabled", "inside", "outside")
REQUEST_FIELDS = ("lang", "tz", "distance_unit", "temp_unit", "lat", "lon", "speed", "direction", "car_status")


def coordinate(value, limit):
    if type(value) not in (int, float, str):
        raise ValueError("Invalid coordinate")
    try:
        number = float(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Invalid coordinate") from exc
    if not math.isfinite(number) or abs(number) > limit:
        raise ValueError("Invalid coordinate")
    return number


def validate_location(value):
    if not isinstance(value, Mapping):
        raise ValueError("Missing reference location")
    lat = coordinate(value.get("latitude"), 90)
    lon = coordinate(value.get("longitude"), 180)
    radius = coordinate(value.get("radius"), 20_100_000)
    if radius <= 0:
        raise ValueError("Invalid radius")
    return {"latitude": lat, "longitude": lon, "radius": radius}


def distance_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl / 2)**2
    return 2 * 6371008.8 * math.asin(math.sqrt(max(0.0, min(1.0, a))))


def request_variables(payload):
    """Pass only documented scalar fields; normalize valid coordinate pairs."""
    result = {}
    for key in REQUEST_FIELDS:
        val = payload.get(key)
        if isinstance(val, str) and len(val) <= 128:
            result[key] = val
        elif type(val) in (int, float):
            try:
                if math.isfinite(val):
                    result[key] = val
            except OverflowError:
                pass
    try:
        lat, lon = coordinate(result.get("lat"), 90), coordinate(result.get("lon"), 180)
    except ValueError:
        result.pop("lat", None)
        result.pop("lon", None)
    else:
        result.update(lat=lat, lon=lon)
    return result


def check_location(cfg, vehicle):
    """Return (rejection message or None, distance or None). Boundary is inside."""
    mode = cfg.get("location_mode", "disabled")
    if mode == "disabled":
        return None, None
    if mode not in MODES:
        return "Invalid location restriction", None
    try:
        ref = validate_location(cfg.get("location"))
    except ValueError:
        return "Invalid reference location", None
    try:
        lat, lon = coordinate(vehicle.get("lat"), 90), coordinate(vehicle.get("lon"), 180)
    except ValueError:
        return "Vehicle location unavailable", None
    distance = distance_m(ref["latitude"], ref["longitude"], lat, lon)
    inside = distance <= ref["radius"]
    if mode == "inside" and not inside:
        return "Vehicle outside permitted area", distance
    if mode == "outside" and inside:
        return "Vehicle inside restricted area", distance
    return None, distance
