from datetime import datetime
from typing import Any, Dict, List, Optional

from app.models.prophet_forecaster import forecast_traffic_2h
from app.models.xgboost_predictor import predict_weather_adjusted_travel_time
from app.services.emission_calculator import (
    MODAL_PARAMS,
    calculate_carbon_offset_impact,
    calculate_mode_cost,
    calculate_mode_duration,
    calculate_weather_adjusted_emission_factor,
)
from app.services.routing_service import get_road_distance_km

PREFERENCE_PROFILES: Dict[str, Dict[str, float]] = {
    "balanced": {"co2": 0.45, "time": 0.35, "cost": 0.20},
    "eco_first": {"co2": 0.65, "time": 0.20, "cost": 0.15},
    "time_first": {"co2": 0.20, "time": 0.65, "cost": 0.15},
    "budget_first": {"co2": 0.25, "time": 0.20, "cost": 0.55},
}


def resolve_criteria_weights(
    preference: str = "balanced",
    custom_weights: Optional[Dict[str, float]] = None,
) -> Dict[str, float]:
    """Resolves and normalizes MCDA weights for CO2 emissions, time, and cost."""
    if preference == "custom" and custom_weights:
        w_co2 = max(float(custom_weights.get("co2", 0.0)), 0.0)
        w_time = max(float(custom_weights.get("time", 0.0)), 0.0)
        w_cost = max(float(custom_weights.get("cost", 0.0)), 0.0)
        total = w_co2 + w_time + w_cost
        if total <= 0.0:
            raise ValueError("Custom MCDA weights must sum to a positive value.")
        return {
            "co2": round(w_co2 / total, 4),
            "time": round(w_time / total, 4),
            "cost": round(w_cost / total, 4),
        }

    if preference not in PREFERENCE_PROFILES:
        raise ValueError(
            f"Unsupported preference '{preference}'. Choose from {list(PREFERENCE_PROFILES.keys())} or 'custom'."
        )
    return dict(PREFERENCE_PROFILES[preference])


def _weather_reliability_score(mode: str, rainfall_mm: float) -> float:
    """
    Computes on-time reliability (0-100) factoring weather resilience:
    Dedicated electrified Metro rail remains ~98% immune to surface monsoon delays.
    """
    rain = max(rainfall_mm, 0.0)
    if mode == "Metro":
        return 98.0
    if mode == "Bus":
        return round(max(86.0 - rain * 1.4, 58.0), 1)
    if mode == "EV":
        return round(max(88.0 - rain * 1.8, 52.0), 1)
    return round(max(87.0 - rain * 2.0, 48.0), 1)


def _mark_pareto_frontier(options: List[Dict[str, Any]]) -> None:
    """Flags transit modes lying on the Pareto-optimal frontier across (CO2, time, cost)."""
    for idx, candidate in enumerate(options):
        dominated = False
        for other_idx, other in enumerate(options):
            if idx == other_idx:
                continue
            no_worse = (
                other["co2_emissions_kg"] <= candidate["co2_emissions_kg"]
                and other["duration_min"] <= candidate["duration_min"]
                and other["estimated_cost_inr"] <= candidate["estimated_cost_inr"]
            )
            strictly_better = (
                other["co2_emissions_kg"] < candidate["co2_emissions_kg"]
                or other["duration_min"] < candidate["duration_min"]
                or other["estimated_cost_inr"] < candidate["estimated_cost_inr"]
            )
            if no_worse and strictly_better:
                dominated = True
                break
        candidate["is_pareto_optimal"] = not dominated


def recommend_optimal_transit_mode(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    departure_time: Optional[datetime] = None,
    rainfall_mm: float = 0.0,
    temperature_c: float = 26.0,
    preference: str = "balanced",
    custom_weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Fulfills Form 2 Milestone (16-12-2026 to 02-01-2027):
    Multi-Criteria Decision Analysis (MCDA) recommendation logic jointly optimizing
    travel duration, monetary cost (INR), and weather-adjusted ARAI CO2 emissions,
    coupled with Facebook Prophet 2-hour departure window timing insights.
    """
    weights = resolve_criteria_weights(preference=preference, custom_weights=custom_weights)
    dep_dt = departure_time or datetime.now()
    hour = dep_dt.hour
    day_of_week = dep_dt.weekday()
    is_peak = 1 if (8 <= hour <= 10 or 17 <= hour <= 20) else 0

    road_info = get_road_distance_km(origin_lat, origin_lon, dest_lat, dest_lon, use_external_osrm=False)
    distance_km = road_info["road_distance_km"]

    # 1. XGBoost base road duration adjusted for live precipitation
    ml_features = {
        "latitude": origin_lat,
        "longitude": origin_lon,
        "hour": hour,
        "day_of_week": day_of_week,
        "is_peak_hour": is_peak,
    }
    xgb_pred = predict_weather_adjusted_travel_time(
        features_dict=ml_features, rainfall_mm=rainfall_mm, distance_km=distance_km
    )
    road_travel_min = xgb_pred["weather_adjusted_travel_time_min"]

    # 2. Prophet 2-hour future traffic forecast for departure window synergy
    prophet_2h = forecast_traffic_2h(
        lat=origin_lat, lon=origin_lon, start_time=dep_dt, rainfall_mm=rainfall_mm
    )
    immediate_congestion = prophet_2h["forecast_series"][0]["predicted_congestion_index"]
    car_speed_kmh = max(min(distance_km / max(road_travel_min / 60.0, 0.05), 80.0), 5.0)

    modes = ["Metro", "Bus", "EV", "ICE_Car"]
    candidates: List[Dict[str, Any]] = []

    for mode in modes:
        duration_min = calculate_mode_duration(mode, distance_km, road_travel_min)
        speed_kmh = car_speed_kmh if mode in ("ICE_Car", "EV") else MODAL_PARAMS[mode]["speed_kmh"]
        ef_g_km = calculate_weather_adjusted_emission_factor(
            mode=mode, speed_kmh=speed_kmh, rainfall_mm=rainfall_mm, temperature_c=temperature_c
        )
        co2_kg = round((distance_km * ef_g_km) / 1000.0, 3)
        cost_inr = calculate_mode_cost(mode, distance_km)
        reliability = _weather_reliability_score(mode, rainfall_mm)

        candidates.append({
            "mode": mode,
            "duration_min": round(duration_min, 1),
            "co2_emissions_kg": co2_kg,
            "estimated_cost_inr": round(cost_inr, 2),
            "emission_factor_g_km": ef_g_km,
            "weather_reliability_score": reliability,
            "badges": [],
        })

    # Normalize criteria using min-max utility (higher = better)
    min_co2 = min(c["co2_emissions_kg"] for c in candidates)
    max_co2 = max(c["co2_emissions_kg"] for c in candidates)
    min_time = min(c["duration_min"] for c in candidates)
    max_time = max(c["duration_min"] for c in candidates)
    min_cost = min(c["estimated_cost_inr"] for c in candidates)
    max_cost = max(c["estimated_cost_inr"] for c in candidates)

    ice_car_ref = next(c for c in candidates if c["mode"] == "ICE_Car")

    for c in candidates:
        s_co2 = 100.0 if max_co2 == min_co2 else ((max_co2 - c["co2_emissions_kg"]) / (max_co2 - min_co2)) * 100.0
        s_time = 100.0 if max_time == min_time else ((max_time - c["duration_min"]) / (max_time - min_time)) * 100.0
        s_cost = 100.0 if max_cost == min_cost else ((max_cost - c["estimated_cost_inr"]) / (max_cost - min_cost)) * 100.0

        utility = (weights["co2"] * s_co2) + (weights["time"] * s_time) + (weights["cost"] * s_cost)
        c["recommendation_score"] = round(utility, 1)
        c["criteria_breakdown"] = {
            "carbon_utility": round(s_co2, 1),
            "time_utility": round(s_time, 1),
            "cost_utility": round(s_cost, 1),
        }
        saved_co2 = max(ice_car_ref["co2_emissions_kg"] - c["co2_emissions_kg"], 0.0)
        saved_cost = max(ice_car_ref["estimated_cost_inr"] - c["estimated_cost_inr"], 0.0)
        c["savings_vs_ice_car"] = {
            "co2_saved_kg": round(saved_co2, 3),
            "cost_saved_inr": round(saved_cost, 2),
            "ecological_offset": calculate_carbon_offset_impact(saved_co2),
        }

    _mark_pareto_frontier(candidates)

    lowest_co2_mode = min(candidates, key=lambda x: x["co2_emissions_kg"])["mode"]
    fastest_mode = min(candidates, key=lambda x: x["duration_min"])["mode"]
    cheapest_mode = min(candidates, key=lambda x: x["estimated_cost_inr"])["mode"]

    candidates.sort(key=lambda x: x["recommendation_score"], reverse=True)
    candidates[0]["badges"].append("Best Overall")
    for c in candidates:
        if c["mode"] == lowest_co2_mode:
            c["badges"].append("Lowest Carbon")
        if c["mode"] == fastest_mode:
            c["badges"].append("Fastest")
        if c["mode"] == cheapest_mode:
            c["badges"].append("Lowest Cost")

    winner = candidates[0]
    best_win = prophet_2h["optimal_departure_window"]
    cong_drop = round(immediate_congestion - best_win["expected_congestion_index"], 1)

    rationale = (
        f"Recommended {winner['mode']} (score {winner['recommendation_score']}/100 under '{preference}' weights): "
        f"{winner['duration_min']} min, {winner['co2_emissions_kg']} kg CO2, ₹{winner['estimated_cost_inr']}."
    )
    if winner["mode"] != "ICE_Car":
        rationale += (
            f" Saves {winner['savings_vs_ice_car']['co2_saved_kg']} kg CO2 and "
            f"₹{winner['savings_vs_ice_car']['cost_saved_inr']} compared to a private ICE car."
        )

    departure_advice = (
        f"Delaying road departure by {best_win['offset_minutes']} min lowers predicted {prophet_2h['corridor_area']} "
        f"congestion by {cong_drop} points ({immediate_congestion} -> {best_win['expected_congestion_index']})."
        if cong_drop >= 3.0 and best_win["offset_minutes"] > 0
        else f"Immediate departure is near optimal for {prophet_2h['corridor_area']} across the next 2 hours."
    )

    return {
        "distance_km": distance_km,
        "preference": preference,
        "weights_used": weights,
        "recommended_mode": winner["mode"],
        "decision_rationale": rationale,
        "departure_timing_advice": departure_advice,
        "prophet_2h_summary": {
            "corridor_area": prophet_2h["corridor_area"],
            "trend_direction": prophet_2h["trend_direction"],
            "immediate_congestion_index": immediate_congestion,
            "optimal_departure_window": best_win,
        },
        "ranked_recommendations": candidates,
    }
