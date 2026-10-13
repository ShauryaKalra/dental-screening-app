"""Nearby dental clinics from OpenStreetMap (Overpass API), with a Google Maps search link as the fallback."""
import math
import time

import httpx

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
USER_AGENT = "dental-screening/0.1 (educational project)"
CACHE_TTL_S, CACHE_MAX = 600, 256


def maps_search_url(lat: float, lng: float) -> str:
    return f"https://www.google.com/maps/search/dentist/@{lat:.5f},{lng:.5f},14z"


def directions_url(lat: float, lng: float) -> str:
    return f"https://www.google.com/maps/dir/?api=1&destination={lat:.6f},{lng:.6f}"


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))


def build_query(lat: float, lng: float, radius_m: int) -> str:
    """Only validated numbers are interpolated, so there is nothing to inject."""
    around = f"(around:{radius_m},{lat:.3f},{lng:.3f})"
    parts = "".join(f'{kind}["{tag}"="dentist"]{around};' for kind in ("node", "way") for tag in ("amenity", "healthcare"))
    return f"[out:json][timeout:15];({parts});out center 60;"


def _address(tags: dict[str, str]) -> str:
    if tags.get("addr:full"):
        return tags["addr:full"]
    street = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x)
    return ", ".join(x for x in (street, tags.get("addr:suburb"), tags.get("addr:city"), tags.get("addr:postcode")) if x)


def parse(elements: list[dict]) -> list[dict]:
    out, seen = [], set()
    for el in elements:
        pos = el if "lat" in el else el.get("center", {})
        if "lat" not in pos or "lon" not in pos:
            continue
        tags = el.get("tags", {})
        key = (el.get("type"), el.get("id"))
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": tags.get("name") or "Dental clinic", "address": _address(tags), "lat": pos["lat"], "lng": pos["lon"],
                    "phone": tags.get("phone") or tags.get("contact:phone"), "website": tags.get("website") or tags.get("contact:website")})
    return out


class ClinicLocator:
    def __init__(self, client: httpx.AsyncClient, url: str = OVERPASS_URL):
        self.client, self.url = client, url
        self._cache: dict[tuple, tuple[float, list[dict]]] = {}

    async def _fetch(self, lat: float, lng: float, radius_m: int) -> list[dict]:
        # Coordinates are rounded to ~110 m before leaving the server: less location shared, better cache hits.
        key = (round(lat, 3), round(lng, 3), radius_m)
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_TTL_S:
            return hit[1]
        res = await self.client.post(self.url, data={"data": build_query(lat, lng, radius_m)})
        res.raise_for_status()
        clinics = parse(res.json()["elements"])
        if len(self._cache) >= CACHE_MAX:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = (time.monotonic(), clinics)
        return clinics

    async def nearby(self, lat: float, lng: float, radius_m: int, limit: int = 15) -> dict:
        base = {"origin": {"lat": lat, "lng": lng}, "radius_m": radius_m, "maps_url": maps_search_url(lat, lng)}
        try:
            found = await self._fetch(lat, lng, radius_m)
        except (httpx.HTTPError, KeyError, ValueError):
            return {**base, "source": "fallback", "clinics": [],
                    "message": "The clinic directory is not reachable right now. You can search on Google Maps instead."}
        clinics = sorted(({**c, "distance_m": round(haversine_m(lat, lng, c["lat"], c["lng"])),
                           "directions_url": directions_url(c["lat"], c["lng"])} for c in found), key=lambda c: c["distance_m"])
        clinics = [c for c in clinics if c["distance_m"] <= radius_m][:limit]
        msg = None if clinics else (f"No clinics found within {radius_m / 1000:g} km in OpenStreetMap. Its coverage varies by area, "
                                    "so try the Google Maps search too.")
        return {**base, "source": "openstreetmap", "clinics": clinics, "message": msg}
