"""OpenStreetMap's Nominatim as a second source of dentists, used when Overpass is down. Same data, different server.
Nominatim's policy asks for at most one request per second and a real User-Agent (the shared client sets one)."""
import asyncio
import math
import time

import httpx

from .base import ProviderError, RawClinic

URL = "https://nominatim.openstreetmap.org/search"
MIN_INTERVAL_S = 1.1


def viewbox(lat: float, lng: float, radius_m: int) -> str:
    """left,top,right,bottom in degrees, a square that covers the search circle."""
    dlat = radius_m / 111_320
    dlng = radius_m / (111_320 * max(math.cos(math.radians(lat)), 0.01))
    return f"{lng - dlng:.5f},{lat + dlat:.5f},{lng + dlng:.5f},{lat - dlat:.5f}"


def parse(hits: list[dict]) -> list[RawClinic]:
    out: list[RawClinic] = []
    seen = set()
    for h in hits:
        try:
            lat, lng = float(h["lat"]), float(h["lon"])
        except (KeyError, ValueError, TypeError):
            continue
        key = (h.get("osm_type"), h.get("osm_id"))
        if key in seen:
            continue
        seen.add(key)
        extra = h.get("extratags") or {}
        # display_name is "Name, street, area, city, state, pincode, country": keep the part after the name
        parts = [p.strip() for p in str(h.get("display_name", "")).split(",")]
        address = ", ".join(parts[1:-1]) if len(parts) > 2 else ""
        out.append({"name": h.get("name") or "Dental clinic", "address": address, "lat": lat, "lng": lng,
                    "phone": extra.get("phone") or extra.get("contact:phone"),
                    "website": extra.get("website") or extra.get("contact:website"),
                    "open_now": None, "rating": None, "rating_count": None})
    return out


class NominatimProvider:
    name, label, lists_clinics, cacheable = "nominatim", "OpenStreetMap", True, True

    def __init__(self, client: httpx.AsyncClient, url: str = URL):
        self.client, self.url = client, url
        self._lock, self._last = asyncio.Lock(), 0.0

    async def search(self, lat: float, lng: float, radius_m: int, limit: int) -> list[RawClinic]:
        async with self._lock:
            wait = self._last + MIN_INTERVAL_S - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                res = await self.client.get(self.url, params={
                    "q": "dentist", "format": "jsonv2", "viewbox": viewbox(lat, lng, radius_m), "bounded": 1,
                    "limit": 40, "extratags": 1, "addressdetails": 0})
                res.raise_for_status()
                return parse(res.json())
            except (httpx.HTTPError, ValueError, TypeError) as e:
                raise ProviderError(type(e).__name__) from None
            finally:
                self._last = time.monotonic()
