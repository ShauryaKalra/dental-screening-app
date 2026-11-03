"""Picks a provider, widens the search, caches in memory, and falls back to a maps link. Never stores or logs coordinates."""
import logging
import time
from collections.abc import Callable

import httpx

from .base import (
    ClinicProvider,
    ProviderError,
    directions_url,
    haversine_m,
    hospital_url,
    maps_search_url,
)
from .fallback import FallbackProvider
from .google import GooglePlacesProvider
from .maps_link import MapsLinkProvider
from .nominatim import NominatimProvider
from .overpass import OverpassProvider

log = logging.getLogger("dental.clinics")
MIN_RESULTS = 3
WIDEN_TO_M = (10_000, 25_000)
CACHE_MAX = 256


def choose_provider(name: str, client: httpx.AsyncClient, google_key: str | None, overpass_url: str) -> ClinicProvider:
    """`auto` uses Google when a key is set and OpenStreetMap otherwise, so the app works with zero keys."""
    if name == "google" and not google_key:
        log.warning("CLINIC_PROVIDER=google but no GOOGLE_PLACES_API_KEY: using the maps link")
        return MapsLinkProvider()
    if name == "google" or (name == "auto" and google_key):
        return GooglePlacesProvider(client, google_key)  # type: ignore[arg-type]
    if name in ("auto", "overpass"):
        return FallbackProvider(OverpassProvider(client, overpass_url), NominatimProvider(client))
    return MapsLinkProvider()


class ClinicService:
    def __init__(self, provider: ClinicProvider, cache_ttl_s: float = 600, clock: Callable[[], float] = time.monotonic):
        self.provider, self.ttl, self.clock = provider, cache_ttl_s, clock
        self._cache: dict[tuple, tuple[float, list]] = {}      # in memory only, keyed by rounded coordinates

    async def _search(self, lat: float, lng: float, radius_m: int, limit: int) -> list:
        p = self.provider
        if not p.cacheable or self.ttl <= 0:
            return await p.search(lat, lng, radius_m, limit)
        key = (p.name, lat, lng, radius_m, limit)
        hit = self._cache.get(key)
        if hit and self.clock() - hit[0] < self.ttl:
            return hit[1]
        found = await p.search(lat, lng, radius_m, limit)
        if len(self._cache) >= CACHE_MAX:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = (self.clock(), found)
        return found

    async def nearby(self, lat: float, lng: float, radius_m: int = 5000, limit: int = 10) -> dict:
        lat, lng = round(lat, 3), round(lng, 3)          # about 110 m: enough for "near me", less location shared
        base = {"origin": {"lat": lat, "lng": lng}, "provider": self.provider.name, "attribution": self.provider.label,
                "maps_url": maps_search_url(lat, lng), "hospital_url": hospital_url(lat, lng),
                "requested_radius_m": radius_m, "radius_m": radius_m, "clinics": [], "message": None}
        if self.provider.lists_clinics:
            try:
                clinics, used = [], radius_m
                for used in [radius_m, *[r for r in WIDEN_TO_M if r > radius_m]]:
                    raw = await self._search(lat, lng, used, limit)
                    clinics = sorted(({**c, "distance_m": round(haversine_m(lat, lng, c["lat"], c["lng"])),
                                       "directions_url": directions_url(c["lat"], c["lng"])} for c in raw), key=lambda c: c["distance_m"])
                    clinics = [c for c in clinics if c["distance_m"] <= used][:limit]
                    if len(clinics) >= MIN_RESULTS:
                        break
                return {**base, "radius_m": used, "clinics": clinics,
                        "message": None if clinics else "none_found"}
            except ProviderError as e:
                log.warning("clinic provider failed", extra={"provider": self.provider.name, "reason": str(e)})   # never the coordinates
                return {**base, "provider": MapsLinkProvider.name, "attribution": MapsLinkProvider.label, "message": "provider_down"}
        return {**base, "message": "link_only"}
