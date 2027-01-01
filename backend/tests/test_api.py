"""
API contract tests: auth gating, input validation, and response shape.
Uses FastAPI's TestClient against the real app (with the real .cbm model -
no mocking), so the model must be present at backend/models/.
"""
SAMPLE = {
    "lat": 23.8103,
    "lon": 90.4125,
    "date": 180,
    "elevation": 10.5,
    "slope": 0.5,
    "landcover": 11,
    "precip_1d": 50.0,
    "precip_3d": 120.0,
    "precip_7d": 200.0,
    "precip_14d": 300.0,
    "dis_last": 1500.0,
    "dis_trend_3": 100.0,
    "dayofyear": 180,
}


def test_health_is_public(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["model_loaded"] is True


def test_predict_without_api_key_is_rejected(client):
    response = client.post("/predict", json=SAMPLE)
    assert response.status_code == 401


def test_predict_with_wrong_api_key_is_rejected(client):
    response = client.post("/predict", json=SAMPLE, headers={"X-API-Key": "wrong-key"})
    assert response.status_code == 401


def test_predict_with_valid_api_key_succeeds(client, auth_headers):
    response = client.post("/predict", json=SAMPLE, headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert 0.0 <= body["flood_probability"] <= 1.0
    assert body["risk_level"] in ("Low", "Medium", "High")
    # Regression check for the risk_level/is_flood_predicted bug (docs/ML_MODEL_AUDIT.md)
    assert body["is_flood_predicted"] == (body["risk_level"] != "Low")


def test_predict_rejects_out_of_range_latitude(client, auth_headers):
    response = client.post("/predict", json={**SAMPLE, "lat": 200.0}, headers=auth_headers)
    assert response.status_code == 422


def test_predict_rejects_coordinates_outside_bangladesh(client, auth_headers):
    """Regression test for docs/ML_MODEL_AUDIT.md's edge-case finding: the
    model previously returned a confident-looking probability for lat=0,
    lon=0 (the middle of the ocean, nowhere near Bangladesh) instead of an
    error. A globally-valid lat/lon that's outside Bangladesh must now be
    rejected, not just a globally-invalid one."""
    response = client.post("/predict", json={**SAMPLE, "lat": 0.0, "lon": 0.0}, headers=auth_headers)
    assert response.status_code == 422


def test_predict_rejects_negative_precipitation(client, auth_headers):
    response = client.post("/predict", json={**SAMPLE, "precip_7d": -10.0}, headers=auth_headers)
    assert response.status_code == 422


def test_predict_error_detail_does_not_leak_internals(client, auth_headers):
    """A malformed-but-schema-valid request that reaches the model (e.g. an
    unsupported landcover code) must not echo raw exception text back to the
    caller (see docs/BACKEND_AUDIT.md #3)."""
    response = client.post("/predict", json={**SAMPLE, "landcover": -999}, headers=auth_headers)
    # Whatever happens - success or failure - the response must never contain
    # a raw Python exception representation.
    text = response.text.lower()
    assert "traceback" not in text
    assert "typeerror" not in text
    assert "valueerror" not in text


def test_history_without_api_key_is_rejected(client):
    response = client.get("/history")
    assert response.status_code == 401


def test_history_with_api_key_returns_list(client, auth_headers):
    response = client.get("/history", headers=auth_headers)
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_history_limit_is_capped(client, auth_headers):
    response = client.get("/history?limit=100000", headers=auth_headers)
    assert response.status_code == 422


def test_weather_endpoints_require_api_key(client):
    assert client.get("/weather/live?lat=23.8&lon=90.4").status_code == 401
    assert client.get("/weather/history?lat=23.8&lon=90.4").status_code == 401


def test_batch_predict_requires_api_key_and_caps_size(client, auth_headers):
    assert client.post("/predict/batch", json={"predictions": [SAMPLE]}).status_code == 401

    too_many = {"predictions": [SAMPLE] * 1001}
    response = client.post("/predict/batch", json=too_many, headers=auth_headers)
    assert response.status_code == 422
