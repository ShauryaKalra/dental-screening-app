import asyncio
import functools
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.clinics import ClinicService, ProviderError, choose_provider
from backend.app.clinics.base import haversine_m, hospital_url, maps_search_url
from backend.app.clinics.google import FIELD_MASK, GooglePlacesProvider
from backend.app.clinics.maps_link import MapsLinkProvider
from backend.app.clinics.overpass import OverpassProvider, build_query
from backend.app.config import Settings
from backend.app.main import create_app


def sync(fn):
    """Runs an async test with asyncio.run, so no async pytest plugin is needed."""
    @functools.wraps(fn)
    def run(*a, **kw):
        return asyncio.run(fn(*a, **kw))
    return run


LAT, LNG = 28.6139, 77.2090          # New Delhi

OVERPASS = {"elements": [
    {"type": "node", "id": 1, "lat": 28.6200, "lon": 77.2100, "tags": {"name": "Far Clinic", "amenity": "dentist", "addr:street": "Main Rd", "addr:housenumber": "5", "addr:city": "Delhi"}},
    {"type": "way", "id": 2, "center": {"lat": 28.6145, "lon": 77.2095}, "tags": {"name": "Near Clinic", "amenity": "dentist", "phone": "+91 11 0000 0000", "website": "https://example.org"}},
    {"type": "node", "id": 3, "lat": 28.6141, "lon": 77.2091, "tags": {"amenity": "dentist"}},
    {"type": "node", "id": 4, "lat": 29.9, "lon": 78.9, "tags": {"name": "Outside Radius", "amenity": "dentist"}},
    {"type": "relation", "id": 5, "tags": {"name": "No Geometry"}},
]}

MANY = {"elements": [{"type": "node", "id": i, "lat": 28.6139 + i * 0.001, "lon": 77.209, "tags": {"name": f"C{i}"}} for i in range(1, 5)]}

GOOGLE = {"places": [
    {"displayName": {"text": "Smile House"}, "formattedAddress": "12 Lane, Delhi", "location": {"latitude": 28.6150, "longitude": 77.2100},
     "nationalPhoneNumber": "011 2345 6789", "websiteUri": "https://smile.example", "rating": 4.4, "userRatingCount": 210,
     "currentOpeningHours": {"openNow": True}},
    {"displayName": {"text": "Bare Minimum"}, "location": {"latitude": 28.6160, "longitude": 77.2110}},
    {"displayName": {"text": "No Location"}},
]}


def mock_client(handler):
    calls: list[httpx.Request] = []

    def wrapped(request: httpx.Request):
        calls.append(request)
        return handler(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(wrapped)), calls


def api(handler, **kw):
    client, calls = mock_client(handler)
    app = create_app(Settings(rate_limit_per_min=10_000, **kw), http_client=client)
    return TestClient(app), calls


# providers

@sync
async def test_overpass_parses_and_skips_geometryless():
    client, calls = mock_client(lambda r: httpx.Response(200, json=OVERPASS))
    found = await OverpassProvider(client).search(LAT, LNG, 5000, 10)
    assert [c["name"] for c in found] == ["Far Clinic", "Near Clinic", "Dental clinic", "Outside Radius"]
    assert "around:5000,28.614,77.209" in calls[0].content.decode().replace("%3A", ":").replace("%2C", ",")


@sync
async def test_google_request_shape_and_parse():
    client, calls = mock_client(lambda r: httpx.Response(200, json=GOOGLE))
    found = await GooglePlacesProvider(client, "KEY123").search(LAT, LNG, 5000, 10)
    req = calls[0]
    assert req.headers["X-Goog-Api-Key"] == "KEY123" and req.headers["X-Goog-FieldMask"] == FIELD_MASK
    body = req.read().decode()
    assert '"includedTypes":["dentist"]' in body.replace(" ", "") and "DISTANCE" in body
    assert [c["name"] for c in found] == ["Smile House", "Bare Minimum"]
    assert found[0]["rating"] == 4.4 and found[0]["rating_count"] == 210 and found[0]["open_now"] is True
    assert found[1]["phone"] is None and found[1]["rating"] is None


@sync
async def test_google_caps_radius_and_count():
    client, calls = mock_client(lambda r: httpx.Response(200, json={}))
    await GooglePlacesProvider(client, "k").search(LAT, LNG, 99_999, 99)
    body = calls[0].read().decode().replace(" ", "")
    assert '"radius":50000.0' in body and '"maxResultCount":20' in body


@pytest.mark.parametrize("provider", ["overpass", "google"])
@pytest.mark.parametrize("handler", [lambda r: httpx.Response(504), lambda r: httpx.Response(200, text="not json"),
                                     lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("slow"))])
@sync
async def test_providers_raise_provider_error(provider, handler):
    client, _ = mock_client(handler)
    p = OverpassProvider(client) if provider == "overpass" else GooglePlacesProvider(client, "k")
    with pytest.raises(ProviderError):
        await p.search(LAT, LNG, 5000, 10)


@sync
async def test_maps_link_provider_lists_nothing():
    assert await MapsLinkProvider().search(LAT, LNG, 5000, 10) == []


# provider choice and fallbacks

def test_choose_provider():
    c, _ = mock_client(lambda r: httpx.Response(200))
    assert choose_provider("auto", c, None, "u").name == "overpass"          # zero keys still gives a working list
    assert choose_provider("auto", c, "k", "u").name == "google"
    assert choose_provider("google", c, None, "u").name == "maps_link"       # asked for google without a key
    assert choose_provider("maps_link", c, "k", "u").name == "maps_link"


def test_zero_keys_endpoint_works_and_falls_back_to_link_when_directory_is_down():
    c, _ = api(lambda r: httpx.Response(503))
    with c:
        d = c.post("/api/clinics", json={"lat": LAT, "lng": LNG}).json()
    assert d["provider"] == "maps_link" and d["clinics"] == [] and d["message"] == "provider_down"
    assert d["maps_url"] == maps_search_url(d["origin"]["lat"], d["origin"]["lng"]) and d["hospital_url"].startswith("https://www.google.com/maps/search/emergency")


def test_maps_link_only_config_never_calls_a_directory():
    c, calls = api(lambda r: httpx.Response(200, json=OVERPASS), clinic_provider="maps_link")
    with c:
        d = c.post("/api/clinics", json={"lat": LAT, "lng": LNG}).json()
    assert d["message"] == "link_only" and d["provider"] == "maps_link" and calls == []


# service behaviour

def test_sorted_by_distance_with_fields_and_attribution():
    c, _calls = api(lambda r: httpx.Response(200, json=OVERPASS))
    with c:
        d = c.post("/api/clinics", json={"lat": LAT, "lng": LNG}).json()
    assert d["provider"] == "overpass" and d["attribution"] == "OpenStreetMap"
    assert [x["name"] for x in d["clinics"]][:2] == ["Dental clinic", "Near Clinic"]
    dist = [x["distance_m"] for x in d["clinics"]]
    assert dist == sorted(dist)
    near = d["clinics"][1]
    assert near["phone"] and near["website"] and near["directions_url"].startswith("https://www.google.com/maps/dir/")
    assert near["rating"] is None and near["open_now"] is None


def test_google_results_carry_rating_and_open_now():
    c, _ = api(lambda r: httpx.Response(200, json=GOOGLE), clinic_provider="google", google_places_api_key="k")
    with c:
        d = c.post("/api/clinics", json={"lat": LAT, "lng": LNG}).json()
    assert d["provider"] == "google" and d["attribution"] == "Google"
    assert d["clinics"][0]["name"] == "Smile House" and d["clinics"][0]["rating"] == 4.4 and d["clinics"][0]["open_now"] is True


def test_radius_widens_when_fewer_than_three_results():
    radii = []

    def handler(request):
        radii.append(int(request.content.decode().split("around%3A")[1].split("%2C")[0]))
        return httpx.Response(200, json={"elements": []})

    c, _ = api(handler)
    with c:
        d = c.post("/api/clinics", json={"lat": LAT, "lng": LNG, "radius_m": 5000}).json()
    assert radii == [5000, 10000, 25000]
    assert d["radius_m"] == 25000 and d["requested_radius_m"] == 5000 and d["message"] == "none_found" and d["clinics"] == []


def test_no_widening_when_enough_results():
    c, calls = api(lambda r: httpx.Response(200, json=MANY))
    with c:
        d = c.post("/api/clinics", json={"lat": LAT, "lng": LNG, "limit": 3}).json()
    assert len(calls) == 1 and d["radius_m"] == 5000 and len(d["clinics"]) == 3


@sync
async def test_cache_ttl_and_rounded_keys():
    now = [1000.0]
    client, calls = mock_client(lambda r: httpx.Response(200, json=MANY))
    svc = ClinicService(OverpassProvider(client), cache_ttl_s=600, clock=lambda: now[0])
    await svc.nearby(LAT, LNG)
    await svc.nearby(LAT + 0.0001, LNG)                      # same ~110 m cell
    assert len(calls) == 1
    now[0] += 599
    await svc.nearby(LAT, LNG)
    assert len(calls) == 1
    now[0] += 2                                              # past 10 minutes
    await svc.nearby(LAT, LNG)
    assert len(calls) == 2
    await svc.nearby(LAT + 0.01, LNG)
    assert len(calls) == 3


@sync
async def test_google_results_are_never_cached():
    client, calls = mock_client(lambda r: httpx.Response(200, json=GOOGLE))
    svc = ClinicService(GooglePlacesProvider(client, "k"), cache_ttl_s=600)
    await svc.nearby(LAT, LNG)
    await svc.nearby(LAT, LNG)
    assert len(calls) == 2 * 3 and not svc._cache            # 3 radius steps each time, because only 2 places came back


def test_origin_and_provider_query_use_rounded_coordinates():
    c, calls = api(lambda r: httpx.Response(200, json=OVERPASS))
    with c:
        d = c.post("/api/clinics", json={"lat": 28.613912345, "lng": 77.209087654}).json()
    assert d["origin"] == {"lat": 28.614, "lng": 77.209}
    assert "28.6139123" not in calls[0].content.decode()


# validation, method and logging

@pytest.mark.parametrize("body", [{"lat": 91, "lng": 0}, {"lat": 0, "lng": 181}, {"lat": "x", "lng": 0}, {"lat": 0},
                                  {"lat": 0, "lng": 0, "radius_m": 100}, {"lat": 0, "lng": 0, "radius_m": 99999},
                                  {"lat": 0, "lng": 0, "limit": 0}, {"lat": 0, "lng": 0, "limit": 50}])
def test_invalid_body_400(body):
    c, calls = api(lambda r: httpx.Response(200, json=OVERPASS))
    with c:
        r = c.post("/api/clinics", json=body)
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request" and calls == []


def test_get_is_not_allowed_so_coordinates_never_sit_in_a_url():
    c, _ = api(lambda r: httpx.Response(200, json=OVERPASS))
    with c:
        assert c.get("/api/clinics", params={"lat": LAT, "lng": LNG}).status_code == 405
        assert c.get("/api/nearby-clinics", params={"lat": LAT, "lng": LNG}).status_code == 404


def test_oversized_json_body_413():
    c, _ = api(lambda r: httpx.Response(200, json=OVERPASS))
    with c:
        assert c.post("/api/clinics", content=b"{" + b" " * 5000 + b"}", headers={"content-type": "application/json"}).status_code == 413


def test_clinics_rate_limited_429():
    client, _ = mock_client(lambda r: httpx.Response(200, json=OVERPASS))
    with TestClient(create_app(Settings(rate_limit_per_min=2), http_client=client)) as c:
        codes = [c.post("/api/clinics", json={"lat": LAT, "lng": LNG}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


@pytest.mark.parametrize("handler", [lambda r: httpx.Response(200, json=OVERPASS), lambda r: httpx.Response(500)])
def test_no_coordinates_in_logs(caplog, handler):
    caplog.set_level(logging.DEBUG)
    c, _ = api(handler)
    with c:
        c.post("/api/clinics", json={"lat": 12.3456789, "lng": 98.7654321})
    text = caplog.text
    for needle in ("12.345", "98.765", "12.3456789", "98.7654321"):
        assert needle not in text


# geocoding

def test_geocode_city_and_pincode(caplog):
    caplog.set_level(logging.DEBUG)
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=[{"lat": "28.61389", "lon": "77.20903", "name": "New Delhi", "display_name": "New Delhi, India"}])

    c, _ = api(handler)
    with c:
        d = c.post("/api/geocode", json={"query": "110001"}).json()
    assert d == {"lat": 28.614, "lng": 77.209, "label": "New Delhi"}
    assert seen[0]["countrycodes"] == "in" and seen[0]["q"] == "110001"
    assert "110001" not in caplog.text                     # a typed place is as sensitive as coordinates


def test_geocode_unknown_place_422_and_outage_500():
    c, _ = api(lambda r: httpx.Response(200, json=[]))
    with c:
        r = c.post("/api/geocode", json={"query": "zzzzzz"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "place_not_found"
    c, _ = api(lambda r: httpx.Response(502))
    with c:
        r = c.post("/api/geocode", json={"query": "Delhi"})
    assert r.status_code == 500 and r.json()["error"]["code"] == "geocoder_unavailable"


@pytest.mark.parametrize("query", ["", "a", "x" * 101])
def test_geocode_validates_query(query):
    c, calls = api(lambda r: httpx.Response(200, json=[]))
    with c:
        assert c.post("/api/geocode", json={"query": query}).status_code == 400
    assert calls == []


def test_query_builder_and_helpers():
    assert "around:2000" in build_query(LAT, LNG, 2000)
    assert abs(haversine_m(28.6139, 77.2090, 19.0760, 72.8777) - 1_153_000) < 15_000
    assert hospital_url(1, 2).endswith("/@1.00000,2.00000,14z")
