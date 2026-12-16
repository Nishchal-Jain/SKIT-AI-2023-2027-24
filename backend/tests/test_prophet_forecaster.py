from datetime import datetime
from pathlib import Path

from app.models.prophet_forecaster import (
    PROPHET_METRICS_PATH,
    PROPHET_MODEL_PATH,
    forecast_traffic_2h,
    get_prophet_model_metrics,
)


def test_prophet_artifacts_exist_and_metrics_valid():
    assert Path(PROPHET_MODEL_PATH).exists()
    assert Path(PROPHET_METRICS_PATH).exists()

    metrics = get_prophet_model_metrics()
    assert "Facebook Prophet" in metrics["model_type"]
    assert metrics["training_days"] > 100
    assert metrics["evaluation_metrics"]["holdout_rmse"] > 0


def test_prophet_2h_forecast_horizon_and_latency():
    # Morning rush start at 08:00 AM
    start = datetime(2026, 12, 16, 8, 0, 0)
    res = forecast_traffic_2h(lat=12.9784, lon=77.6408, start_time=start, rainfall_mm=0.0)

    assert res["corridor_area"] == "Indiranagar"
    assert len(res["forecast_series"]) == 8
    assert res["horizon_minutes"] == 105
    # Verify NFR-001 sub-200ms cached inference target
    assert res["inference_latency_ms"] < 200.0

    # Check Prophet decomposition components present
    first = res["forecast_series"][0]
    assert set(first["components"].keys()) == {"trend_g", "weekly_s", "hourly_h", "weather_w"}
    assert first["lower_bound"] <= first["predicted_congestion_index"] <= first["upper_bound"]


def test_prophet_peak_vs_offpeak_and_weather_regressor():
    peak = forecast_traffic_2h(
        lat=12.9784, lon=77.6408, start_time=datetime(2026, 12, 16, 18, 0, 0), rainfall_mm=0.0
    )
    night = forecast_traffic_2h(
        lat=12.9784, lon=77.6408, start_time=datetime(2026, 12, 16, 2, 0, 0), rainfall_mm=0.0
    )
    rainy_peak = forecast_traffic_2h(
        lat=12.9784, lon=77.6408, start_time=datetime(2026, 12, 16, 18, 0, 0), rainfall_mm=8.0
    )

    # Evening rush hour (6 PM) must show higher congestion than 2 AM night
    assert peak["forecast_series"][0]["predicted_congestion_index"] > night["forecast_series"][0]["predicted_congestion_index"]
    # Heavy rain increases predicted congestion or slows speed
    assert rainy_peak["forecast_series"][0]["predicted_congestion_index"] >= peak["forecast_series"][0]["predicted_congestion_index"]
    assert rainy_peak["forecast_series"][0]["predicted_speed_kmh"] <= peak["forecast_series"][0]["predicted_speed_kmh"]
