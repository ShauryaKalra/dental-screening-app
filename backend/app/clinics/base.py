"""Clinic provider interface and the small helpers every provider shares."""
import math
from typing import Protocol, TypedDict


class RawClinic(TypedDict, total=False):
    name: str
    address: str
    lat: float
    lng: float
    phone: str | None
    website: str | None
    open_now: bool | None
    rating: float | None
    rating_count: int | None


class ProviderError(Exception):
    """The provider could not answer (network, bad status, unexpected payload). Never carries user data."""


class ClinicProvider(Protocol):
    name: str                 # stable id, used in config and logs
    label: str                # shown to users, e.g. "OpenStreetMap" or "Google"
    lists_clinics: bool       # False for the maps-link provider, which can only hand over a link
    cacheable: bool           # False when the provider's terms do not allow keeping its results

    async def search(self, lat: float, lng: float, radius_m: int, limit: int) -> list[RawClinic]: ...


def maps_search_url(lat: float, lng: float) -> str:
    return f"https://www.google.com/maps/search/dentist/@{lat:.5f},{lng:.5f},14z"


def hospital_url(lat: float, lng: float) -> str:
    return f"https://www.google.com/maps/search/emergency+hospital/@{lat:.5f},{lng:.5f},14z"


def directions_url(lat: float, lng: float) -> str:
    return f"https://www.google.com/maps/dir/?api=1&destination={lat:.6f},{lng:.6f}"


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))
