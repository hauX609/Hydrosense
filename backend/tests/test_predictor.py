"""
Unit tests for app/predictor.py. These exercise the actual shipped
.cbm model (no mocking) - see docs/ML_MODEL_AUDIT.md for the broader
black-box behavioral audit this complements.
"""
import pytest

from app.predictor import FloodPredictor
from app.models import PredictionRequest

SAMPLE = dict(
    lat=23.8103,
    lon=90.4125,
    date=180,
    elevation=10.5,
    slope=0.5,
    landcover=11,
    precip_1d=50.0,
    precip_3d=120.0,
    precip_7d=200.0,
    precip_14d=300.0,
    dis_last=1500.0,
    dis_trend_3=100.0,
    dayofyear=180,
)


@pytest.fixture(scope="module")
def predictor():
    p = FloodPredictor()
    assert p.load_model() is True
    return p


def test_model_loads(predictor):
    assert predictor.model_loaded is True
    assert len(predictor.feature_names) == 13


def test_predict_returns_valid_probability(predictor):
    response = predictor.predict(PredictionRequest(**SAMPLE))
    assert 0.0 <= response.flood_probability <= 1.0
    assert 0.0 <= response.confidence <= 1.0
    assert response.risk_level in ("Low", "Medium", "High")


@pytest.mark.parametrize(
    "probability,expected_level",
    [(0.0, "Low"), (0.29, "Low"), (0.3, "Medium"), (0.59, "Medium"), (0.6, "High"), (1.0, "High")],
)
def test_risk_level_thresholds(predictor, probability, expected_level):
    assert predictor._calculate_risk_level(probability) == expected_level


def test_is_flood_predicted_matches_risk_level(predictor):
    """Regression test for the risk_level/is_flood_predicted inconsistency
    found during the ML audit (docs/ML_MODEL_AUDIT.md): is_flood_predicted
    must never disagree with risk_level for the same prediction.
    """
    for precip in [0, 50, 200, 500, 1000]:
        row = {**SAMPLE, "precip_7d": float(precip)}
        response = predictor.predict(PredictionRequest(**row))
        if response.risk_level == "Low":
            assert response.is_flood_predicted is False
        else:
            assert response.is_flood_predicted is True


def test_predict_batch_matches_single_predictions(predictor):
    requests = [PredictionRequest(**SAMPLE), PredictionRequest(**{**SAMPLE, "lat": 22.0})]
    batch_responses = predictor.predict_batch(requests)
    single_responses = [predictor.predict(r) for r in requests]

    assert len(batch_responses) == len(requests)
    for batch_r, single_r in zip(batch_responses, single_responses):
        assert batch_r.flood_probability == pytest.approx(single_r.flood_probability)
        assert batch_r.risk_level == single_r.risk_level
        assert batch_r.is_flood_predicted == single_r.is_flood_predicted


def test_predict_handles_nan_in_unconstrained_field(predictor):
    """Most numeric fields reject NaN via Pydantic's ge/le constraints
    (greater_than_equal comparisons with NaN are always False), but a few
    fields (elevation, dis_trend_3) have no such bound and let NaN through
    to predictor._prepare_input, which fills it with 0.0. Confirm that path
    doesn't crash and stays within a valid probability range."""
    request = PredictionRequest(**{**SAMPLE, "elevation": float("nan")})
    response = predictor.predict(request)
    assert 0.0 <= response.flood_probability <= 1.0


def test_raises_when_model_not_loaded():
    p = FloodPredictor()
    with pytest.raises(RuntimeError):
        p.predict(PredictionRequest(**SAMPLE))
