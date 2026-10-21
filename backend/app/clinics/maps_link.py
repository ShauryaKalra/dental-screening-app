"""No API at all: the service answers with a Google Maps link for "dentist near me" at the given point."""
from .base import RawClinic


class MapsLinkProvider:
    name, label, lists_clinics, cacheable = "maps_link", "Google Maps", False, False

    async def search(self, lat: float, lng: float, radius_m: int, limit: int) -> list[RawClinic]:
        return []
