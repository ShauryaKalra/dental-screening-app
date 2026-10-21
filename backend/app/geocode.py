"""Turns a typed city or pincode into coordinates with OpenStreetMap's Nominatim, called from the server so the
visitor's IP address is not shared with it. Nominatim's policy asks for at most one request per second."""
import asyncio
import time

import httpx

URL = "https://nominatim.openstreetmap.org/search"
MIN_INTERVAL_S = 1.1


class GeocodeError(Exception):
    pass


class Geocoder:
    def __init__(self, client: httpx.AsyncClient, url: str = URL, country: str = "in"):
        self.client, self.url, self.country = client, url, country
        self._lock, self._last = asyncio.Lock(), 0.0

    async def find(self, query: str) -> dict | None:
        """Returns {lat, lng, label} with coordinates rounded to 3 decimals, None if the place is unknown."""
        async with self._lock:
            wait = self._last + MIN_INTERVAL_S - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                res = await self.client.get(self.url, params={"q": query, "format": "jsonv2", "limit": 1,
                                                              "countrycodes": self.country, "addressdetails": 0})
                res.raise_for_status()
                hits = res.json()
            except (httpx.HTTPError, ValueError) as e:
                raise GeocodeError(type(e).__name__) from None
            finally:
                self._last = time.monotonic()
        if not hits:
            return None
        try:
            return {"lat": round(float(hits[0]["lat"]), 3), "lng": round(float(hits[0]["lon"]), 3),
                    "label": str(hits[0].get("name") or hits[0].get("display_name", ""))[:80]}
        except (KeyError, ValueError, TypeError):
            raise GeocodeError("bad_payload") from None
