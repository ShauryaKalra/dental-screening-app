"""OpenStreetMap through the Overpass API. Free and keyless, but coverage is thin in many places, India included."""
import httpx

from .base import ProviderError, RawClinic

URL = "https://overpass-api.de/api/interpreter"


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


def parse(elements: list[dict]) -> list[RawClinic]:
    out: list[RawClinic] = []
    seen = set()
    for el in elements:
        pos = el if "lat" in el else el.get("center", {})
        if "lat" not in pos or "lon" not in pos:
            continue
        key = (el.get("type"), el.get("id"))
        if key in seen:
            continue
        seen.add(key)
        tags = el.get("tags", {})
        out.append({"name": tags.get("name") or "Dental clinic", "address": _address(tags), "lat": pos["lat"], "lng": pos["lon"],
                    "phone": tags.get("phone") or tags.get("contact:phone"), "website": tags.get("website") or tags.get("contact:website"),
                    "open_now": None, "rating": None, "rating_count": None})
    return out


class OverpassProvider:
    name, label, lists_clinics, cacheable = "overpass", "OpenStreetMap", True, True

    def __init__(self, client: httpx.AsyncClient, url: str = URL):
        self.client, self.url = client, url

    async def search(self, lat: float, lng: float, radius_m: int, limit: int) -> list[RawClinic]:
        try:
            res = await self.client.post(self.url, data={"data": build_query(lat, lng, radius_m)}, timeout=6)   # short, so the backup still fits
            res.raise_for_status()
            return parse(res.json()["elements"])
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as e:
            raise ProviderError(type(e).__name__) from None
