import json
import math
import os
import time
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")

import numpy as np
import pandas as pd
from prophet import Prophet
from prophet.serialize import model_from_json, model_to_json
from sklearn.metrics import mean_absolute_error, mean_squared_error

from app.core.config import settings
from app.services.data_ingestion import AREA_COORDS
from app.services.emission_calculator import haversine_distance_km

PROPHET_MODEL_PATH = settings.BASE_DIR / "data" / "processed" / "prophet_traffic.json"
PROPHET_METRICS_PATH = settings.BASE_DIR / "data" / "processed" / "prophet_metrics.json"

# Bengaluru diurnal rush-hour modulation h(t) in congestion index points (Equation Section 9)
# Reflects morning tech-corridor rush (08:00-10:30) and heavier evening peak (17:00-20:30)
HOURLY_CONGESTION_DELTA = {
    0: -26.0, 1: -28.0, 2: -29.0, 3: -29.0, 4: -26.0, 5: -18.0,
    6: -9.0, 7: 1.5, 8: 12.5, 9: 18.0, 10: 14.0, 11: 6.5,
    12: 4.5, 13: 5.5, 14: 4.0, 15: 6.0, 16: 10.5, 17: 17.5,
    18: 22.0, 19: 21.0, 20: 14.5, 21: 6.0, 22: -5.0, 23: -16.0,
}

# Monitored corridor average speed baselines calibrated against Bangalore Traffic Pulse
DEFAULT_AREA_BASELINES = {
    "Indiranagar": {"congestion": 82.0, "speed_kmh": 31.5},
    "Koramangala": {"congestion": 80.5, "speed_kmh": 32.0},
    "Jayanagar": {"congestion": 68.0, "speed_kmh": 38.0},
    "Whitefield": {"congestion": 76.0, "speed_kmh": 34.5},
    "Electronic City": {"congestion": 64.0, "speed_kmh": 40.0},
}


def _nearest_monitored_area(lat: float, lon: float) -> str:
    """Maps GPS coordinates to nearest monitored Bengaluru corridor."""
    best_area = "Indiranagar"
    best_dist = float("inf")
    for area, (a_lat, a_lon) in AREA_COORDS.items():
        if area not in DEFAULT_AREA_BASELINES:
            continue
        dist = haversine_distance_km(lat, lon, a_lat, a_lon)
        if dist < best_dist:
            best_dist = dist
            best_area = area
    return best_area


def _interpolated_hourly_effect(dt: datetime) -> float:
    """Smoothly interpolates diurnal hourly seasonality h(t) to sub-hour timestamps."""
    h0 = dt.hour
    h1 = (h0 + 1) % 24
    frac = dt.minute / 60.0
    v0 = HOURLY_CONGESTION_DELTA[h0]
    v1 = HOURLY_CONGESTION_DELTA[h1]
    return round(v0 + (v1 - v0) * frac, 2)


def _rainfall_to_weather_severity(rainfall_mm: float) -> float:
    """Maps rainfall (mm/hr) onto normalized [0, 1] weather severity regressor w(t)."""
    if rainfall_mm <= 0.0:
        return 0.0
    return round(min(max(rainfall_mm / 12.0, 0.15), 1.0), 3)


def train_and_serialize_prophet(
    csv_path: Optional[str] = None,
    output_model_path: Optional[Path] = None,
    output_metrics_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Trains Facebook Prophet on cleaned Bengaluru historical traffic records with:
    - Trend g(t)
    - Weekly seasonality s(t) & Yearly seasonality
    - Weather severity external regressor w(t)
    Evaluates hold-out error and serializes the model to JSON for sub-200ms inference.
    """
    data_file = Path(csv_path) if csv_path else Path(settings.PROCESSED_DATA_PATH)
    if not data_file.exists():
        raise FileNotFoundError(f"Processed dataset not found at {data_file}")

    df = pd.read_csv(data_file)
    daily = (
        df.groupby("timestamp")
        .agg(
            y=("Congestion Level", "mean"),
            weather_severity=("Weather Conditions", lambda s: float((s != "Clear").mean())),
        )
        .reset_index()
        .rename(columns={"timestamp": "ds"})
    )
    daily["ds"] = pd.to_datetime(daily["ds"])
    daily = daily.sort_values("ds").reset_index(drop=True)

    # Hold out last 60 days for deterministic temporal validation
    split_idx = max(len(daily) - 60, int(len(daily) * 0.85))
    train_df = daily.iloc[:split_idx].copy()
    test_df = daily.iloc[split_idx:].copy()

    val_model = Prophet(weekly_seasonality=True, yearly_seasonality=True, daily_seasonality=False)
    val_model.add_regressor("weather_severity")
    val_model.fit(train_df)

    val_pred = val_model.predict(test_df[["ds", "weather_severity"]])
    rmse = float(np.sqrt(mean_squared_error(test_df["y"], val_pred["yhat"])))
    mae = float(mean_absolute_error(test_df["y"], val_pred["yhat"]))

    # Fit final production Prophet model on complete historical series
    prod_model = Prophet(weekly_seasonality=True, yearly_seasonality=True, daily_seasonality=False)
    prod_model.add_regressor("weather_severity")
    prod_model.fit(daily)

    model_file = output_model_path or PROPHET_MODEL_PATH
    metrics_file = output_metrics_path or PROPHET_METRICS_PATH
    os.makedirs(model_file.parent, exist_ok=True)
    with open(model_file, "w", encoding="utf-8") as f:
        f.write(model_to_json(prod_model))

    # Extract area-level congestion baselines from real dataset
    area_stats = (
        df.groupby("Area Name")
        .agg(congestion=("Congestion Level", "mean"), speed_kmh=("Average Speed", "mean"))
        .to_dict(orient="index")
    )
    global_mean_congestion = float(df["Congestion Level"].mean())

    metrics_payload = {
        "model_type": "Facebook Prophet Additive Forecaster",
        "equation": "Y(t) = g(t) + s(t) + h(t) + beta*w(t) + eps",
        "training_days": int(len(daily)),
        "source_rows": int(len(df)),
        "validation_holdout_days": int(len(test_df)),
        "evaluation_metrics": {
            "holdout_rmse": round(rmse, 4),
            "holdout_mae": round(mae, 4),
        },
        "global_mean_congestion": round(global_mean_congestion, 2),
        "area_baselines": {
            k: {"congestion": round(float(v["congestion"]), 2), "speed_kmh": round(float(v["speed_kmh"]), 2)}
            for k, v in area_stats.items()
        },
        "serialized_at": datetime.now().isoformat(),
    }

    with open(metrics_file, "w", encoding="utf-8") as f:
        json.dump(metrics_payload, f, indent=2)

    _load_cached_prophet_bundle.cache_clear()
    return metrics_payload


@lru_cache(maxsize=1)
def _load_cached_prophet_bundle() -> Dict[str, Any]:
    """Loads serialized Prophet model and metadata into memory once."""
    if not PROPHET_MODEL_PATH.exists() or not PROPHET_METRICS_PATH.exists():
        train_and_serialize_prophet()

    with open(PROPHET_MODEL_PATH, "r", encoding="utf-8") as f:
        model = model_from_json(f.read())
    with open(PROPHET_METRICS_PATH, "r", encoding="utf-8") as f:
        meta = json.load(f)

    return {"model": model, "meta": meta}


def get_prophet_model_metrics() -> Dict[str, Any]:
    """Returns serialized Prophet validation metrics and metadata."""
    bundle = _load_cached_prophet_bundle()
    return bundle["meta"]


def forecast_traffic_2h(
    lat: float = 12.9716,
    lon: float = 77.5946,
    start_time: Optional[datetime] = None,
    rainfall_mm: float = 0.0,
    steps: int = 8,
    step_minutes: int = 15,
) -> Dict[str, Any]:
    """
    Generates a 2-hour future traffic congestion & speed forecast using the serialized
    Facebook Prophet model decomposed into trend g(t), weekly seasonality s(t),
    diurnal hourly curve h(t), and weather regressor w(t).
    """
    t0 = time.perf_counter()
    bundle = _load_cached_prophet_bundle()
    model: Prophet = bundle["model"]
    meta: Dict[str, Any] = bundle["meta"]

    base_dt = start_time or datetime.now()
    area = _nearest_monitored_area(lat, lon)
    area_baselines = meta.get("area_baselines", DEFAULT_AREA_BASELINES)
    global_mean = float(meta.get("global_mean_congestion", 72.0))
    area_mean = float(area_baselines.get(area, {}).get("congestion", global_mean))
    area_offset = area_mean - global_mean

    weather_sev = _rainfall_to_weather_severity(rainfall_mm)
    timestamps = [base_dt + timedelta(minutes=i * step_minutes) for i in range(steps)]

    # Prophet requires tz-naive timestamps
    naive_ds = [ts.replace(tzinfo=None) for ts in timestamps]
    future_df = pd.DataFrame({"ds": naive_ds, "weather_severity": [weather_sev] * steps})
    pred_df = model.predict(future_df)

    # Extra weather congestion pressure during heavy rainfall events
    rain_congestion_boost = min(max(rainfall_mm, 0.0) * 1.35, 16.0)

    forecast_points: List[Dict[str, Any]] = []
    for idx, ts in enumerate(timestamps):
        row = pred_df.iloc[idx]
        hourly_h = _interpolated_hourly_effect(ts)

        raw_yhat = float(row["yhat"]) + area_offset + hourly_h + rain_congestion_boost
        spread = max((float(row["yhat_upper"]) - float(row["yhat_lower"])) / 2.0, 3.5)

        congestion_idx = round(min(max(raw_yhat, 12.0), 99.0), 1)
        lower_idx = round(min(max(congestion_idx - spread, 5.0), congestion_idx), 1)
        upper_idx = round(min(max(congestion_idx + spread, congestion_idx), 100.0), 1)

        # Convert predicted congestion index into effective arterial road speed (km/h)
        # 15% congestion -> ~44 km/h free-flow; 95% congestion -> ~12 km/h gridlock
        predicted_speed = round(max(48.0 - (congestion_idx * 0.37), 9.0), 1)
        delay_multiplier = round(25.0 / predicted_speed, 2)

        forecast_points.append({
            "step_minutes": idx * step_minutes,
            "timestamp": ts.isoformat(),
            "predicted_congestion_index": congestion_idx,
            "lower_bound": lower_idx,
            "upper_bound": upper_idx,
            "predicted_speed_kmh": predicted_speed,
            "delay_multiplier": delay_multiplier,
            "components": {
                "trend_g": round(float(row["trend"]), 2),
                "weekly_s": round(float(row.get("weekly", 0.0)), 2),
                "hourly_h": hourly_h,
                "weather_w": round(float(row.get("weather_severity", 0.0)) + rain_congestion_boost, 2),
            },
        })

    start_cong = forecast_points[0]["predicted_congestion_index"]
    end_cong = forecast_points[-1]["predicted_congestion_index"]
    delta = round(end_cong - start_cong, 1)
    if delta >= 4.0:
        trend_dir = "rising"
    elif delta <= -4.0:
        trend_dir = "falling"
    else:
        trend_dir = "stable"

    best_slot = min(forecast_points, key=lambda p: p["predicted_congestion_index"])
    inference_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return {
        "corridor_area": area,
        "horizon_minutes": (steps - 1) * step_minutes,
        "rainfall_mm": rainfall_mm,
        "weather_severity_regressor": weather_sev,
        "trend_direction": trend_dir,
        "congestion_change_2h": delta,
        "optimal_departure_window": {
            "recommended_timestamp": best_slot["timestamp"],
            "offset_minutes": best_slot["step_minutes"],
            "expected_congestion_index": best_slot["predicted_congestion_index"],
            "expected_speed_kmh": best_slot["predicted_speed_kmh"],
        },
        "forecast_series": forecast_points,
        "inference_latency_ms": inference_ms,
    }


if __name__ == "__main__":
    summary = train_and_serialize_prophet()
    print(json.dumps(summary, indent=2))
