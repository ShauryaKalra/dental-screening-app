import asyncio

import httpx
import pytest

from backend.app.clinics import ProviderError
from backend.app.clinics.fallback import FallbackProvider
from backend.app.clinics.nominatim import NominatimProvider, parse, viewbox


class Down:
    name, label, lists_clinics, cacheable = "overpass", "OpenStreetMap", True, True

    async def search(self, *a):
        raise ProviderError("ReadTimeout")


class Empty(Down):
    async def search(self, *a):
        return []


def test_parse_keeps_name_address_and_contact():
    hits = [{"osm_type": "node", "osm_id": 1, "lat": "28.6", "lon": "77.2", "name": "Smile Dental",
             "display_name": "Smile Dental, 5 Main Road, Karol Bagh, Delhi, 110005, India", "extratags": {"phone": "+91 11 1"}},
            {"osm_type": "node", "osm_id": 1, "lat": "28.6", "lon": "77.2"}, {"lat": "x", "lon": "y"}]
    out = parse(hits)
    assert len(out) == 1 and out[0]["name"] == "Smile Dental" and out[0]["phone"] == "+91 11 1"
    assert out[0]["address"] == "5 Main Road, Karol Bagh, Delhi, 110005"


def test_viewbox_is_left_top_right_bottom():
    l, t, r, b = map(float, viewbox(28.6, 77.2, 5000).split(","))
    assert l < 77.2 < r and b < 28.6 < t


def test_backup_used_only_on_failure():
    def handler(request):
        assert request.url.params["bounded"] == "1"
        return httpx.Response(200, json=[{"osm_type": "node", "osm_id": 2, "lat": "28.61", "lon": "77.21", "name": "A"}])
    nom = NominatimProvider(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    got = asyncio.run(FallbackProvider(Down(), nom).search(28.6, 77.2, 5000, 10))
    assert got[0]["name"] == "A"
    assert asyncio.run(FallbackProvider(Empty(), nom).search(28.6, 77.2, 5000, 10)) == []


def test_both_down_raises():
    nom = NominatimProvider(httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    with pytest.raises(ProviderError):
        asyncio.run(FallbackProvider(Down(), nom).search(28.6, 77.2, 5000, 10))
