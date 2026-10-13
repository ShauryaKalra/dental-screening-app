import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.clinics import build_query, haversine_m, maps_search_url
from backend.app.config import Settings
from backend.app.main import create_app

LAT, LNG = 28.6139, 77.2090          # New Delhi

OVERPASS = {"elements": [
    {"type": "node", "id": 1, "lat": 28.6200, "lon": 77.2100, "tags": {"name": "Far Clinic", "amenity": "dentist", "addr:street": "Main Rd", "addr:housenumber": "5", "addr:city": "Delhi"}},
    {"type": "way", "id": 2, "center": {"lat": 28.6145, "lon": 77.2095}, "tags": {"name": "Near Clinic", "amenity": "dentist", "phone": "+91 11 0000 0000", "website": "https://example.org"}},
    {"type": "node", "id": 3, "lat": 28.6141, "lon": 77.2091, "tags": {"amenity": "dentist"}},
    {"type": "node", "id": 4, "lat": 29.9, "lon": 78.9, "tags": {"name": "Outside Radius", "amenity": "dentist"}},
    {"type": "relation", "id": 5, "tags": {"name": "No Geometry"}},
]}


def make_client(handler, **kw):
    calls = []

    def wrapped(request: httpx.Request):
        calls.append(request)
        return handler(request)

    cfg = Settings(rate_limit_per_min=10_000, **kw)
    app = create_app(cfg, http_client=httpx.AsyncClient(transport=httpx.MockTransport(wrapped)))
    return TestClient(app), calls


def test_sorted_by_distance_with_fields():
    c, calls = make_client(lambda r: httpx.Response(200, json=OVERPASS))
    with c:
        d = c.get("/api/nearby-clinics", params={"lat": LAT, "lng": LNG}).json()
    assert d["source"] == "openstreetmap" and d["message"] is None
    names = [x["name"] for x in d["clinics"]]
    assert names == ["Dental clinic", "Near Clinic", "Far Clinic"]            # unnamed node is closest; relation and far-away ones dropped
    assert [x["distance_m"] for x in d["clinics"]] == sorted(x["distance_m"] for x in d["clinics"])
    near = d["clinics"][1]
    assert near["phone"] and near["website"] and near["directions_url"].startswith("https://www.google.com/maps/dir/")
    assert d["clinics"][2]["address"] == "5 Main Rd, Delhi"
    assert d["maps_url"] == maps_search_url(LAT, LNG) and "/search/dentist/@" in d["maps_url"]
    assert len(calls) == 1


def test_query_sent_with_rounded_coordinates_and_radius():
    c, calls = make_client(lambda r: httpx.Response(200, json=OVERPASS))
    with c:
        c.get("/api/nearby-clinics", params={"lat": 28.613912345, "lng": 77.209087654, "radius_m": 3000})
    body = calls[0].content.decode()
    assert "28.614%2C77.209" in body or "28.614,77.209" in body
    assert "28.6139123" not in body and "around%3A3000" in body or "around:3000" in body


def test_overpass_failure_falls_back_to_maps_link():
    for handler in (lambda r: httpx.Response(504), lambda r: httpx.Response(200, text="not json"),
                    lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("slow"))):
        c, _ = make_client(handler)
        with c:
            r = c.get("/api/nearby-clinics", params={"lat": LAT, "lng": LNG})
        d = r.json()
        assert r.status_code == 200 and d["source"] == "fallback" and d["clinics"] == []
        assert d["maps_url"] == maps_search_url(LAT, LNG) and d["message"]


def test_no_results_explains_osm_coverage():
    c, _ = make_client(lambda r: httpx.Response(200, json={"elements": []}))
    with c:
        d = c.get("/api/nearby-clinics", params={"lat": LAT, "lng": LNG}).json()
    assert d["source"] == "openstreetmap" and d["clinics"] == [] and "coverage" in d["message"]


def test_nearby_requests_are_cached():
    c, calls = make_client(lambda r: httpx.Response(200, json=OVERPASS))
    with c:
        c.get("/api/nearby-clinics", params={"lat": LAT, "lng": LNG})
        c.get("/api/nearby-clinics", params={"lat": LAT + 0.0001, "lng": LNG})    # same ~110 m cell
        c.get("/api/nearby-clinics", params={"lat": LAT + 0.05, "lng": LNG})
    assert len(calls) == 2


@pytest.mark.parametrize("params", [{"lat": 91, "lng": 0}, {"lat": 0, "lng": 181}, {"lat": "x", "lng": 0}, {"lat": 0},
                                    {"lat": 0, "lng": 0, "radius_m": 100}, {"lat": 0, "lng": 0, "radius_m": 99999}])
def test_invalid_params_400(params):
    c, calls = make_client(lambda r: httpx.Response(200, json=OVERPASS))
    with c:
        assert c.get("/api/nearby-clinics", params=params).status_code == 400
    assert calls == []


def test_default_radius_is_configurable():
    c, _ = make_client(lambda r: httpx.Response(200, json=OVERPASS), clinic_radius_m=2000)
    with c:
        d = c.get("/api/nearby-clinics", params={"lat": LAT, "lng": LNG}).json()
    assert d["radius_m"] == 2000 and "around:2000" in build_query(LAT, LNG, 2000)


def test_haversine_known_distance():
    assert abs(haversine_m(28.6139, 77.2090, 19.0760, 72.8777) - 1_153_000) < 15_000       # Delhi to Mumbai
