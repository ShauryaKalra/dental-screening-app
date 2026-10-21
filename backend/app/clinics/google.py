"""Google Places API (New), Nearby Search. Needs GOOGLE_PLACES_API_KEY.

Cost: the field mask below asks for phone, website, rating and opening hours, which are billed at a higher tier than
name and address. Drop fields from FIELD_MASK to spend less.
Terms: results are shown with Google attribution and the rating is labelled "Google rating". Google's terms restrict
storing Places content, so this provider is marked not cacheable and nothing it returns is kept.
"""
import httpx

from .base import ProviderError, RawClinic

URL = "https://places.googleapis.com/v1/places:searchNearby"
FIELD_MASK = ",".join(f"places.{f}" for f in (
    "displayName", "formattedAddress", "location", "nationalPhoneNumber", "websiteUri",
    "rating", "userRatingCount", "currentOpeningHours.openNow"))
MAX_RADIUS_M = 50_000      # the API's own limit


def parse(places: list[dict]) -> list[RawClinic]:
    out: list[RawClinic] = []
    for p in places:
        loc = p.get("location") or {}
        if "latitude" not in loc or "longitude" not in loc:
            continue
        out.append({"name": (p.get("displayName") or {}).get("text") or "Dental clinic", "address": p.get("formattedAddress", ""),
                    "lat": loc["latitude"], "lng": loc["longitude"], "phone": p.get("nationalPhoneNumber"),
                    "website": p.get("websiteUri"), "open_now": (p.get("currentOpeningHours") or {}).get("openNow"),
                    "rating": p.get("rating"), "rating_count": p.get("userRatingCount")})
    return out


class GooglePlacesProvider:
    name, label, lists_clinics, cacheable = "google", "Google", True, False

    def __init__(self, client: httpx.AsyncClient, api_key: str, url: str = URL):
        self.client, self.url, self._key = client, url, api_key

    async def search(self, lat: float, lng: float, radius_m: int, limit: int) -> list[RawClinic]:
        body = {"includedTypes": ["dentist"], "maxResultCount": min(max(limit, 1), 20), "rankPreference": "DISTANCE",
                "locationRestriction": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": float(min(radius_m, MAX_RADIUS_M))}}}
        try:
            res = await self.client.post(self.url, json=body, headers={"X-Goog-Api-Key": self._key, "X-Goog-FieldMask": FIELD_MASK})
            res.raise_for_status()
            return parse(res.json().get("places", []))
        except (httpx.HTTPError, ValueError, TypeError, AttributeError) as e:
            raise ProviderError(type(e).__name__) from None
