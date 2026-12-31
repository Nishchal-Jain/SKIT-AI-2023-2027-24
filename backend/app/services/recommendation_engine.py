from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from app.models.prophet_forecaster import forecast_traffic_2h
from app.models.xgboost_predictor import predict_weather_adjusted_travel_time
from app.services.emission_calculator import (
    MODAL_PARAMS,
    calculate_carbon_offset_impact,
    calculate_mode_cost,
    calculate_mode_duration,
    calculate_weather_adjusted_emission_factor,
    haversine_distance_km,
)
from app.services.gtfs_parser import find_nearest_transit_stops
from app.services.routing_service import (
    URBAN_CIRCUITY_FACTOR,
    _compute_access_leg_metrics,
    evaluate_transit_viability,
    get_road_distance_km,
)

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

    # 3. GTFS spatial snapping for true door-to-door reachability & first/last-mile legs
    origin_stops = find_nearest_transit_stops(origin_lat, origin_lon)
    dest_stops = find_nearest_transit_stops(dest_lat, dest_lon)

    modes = ["Metro", "Bus", "EV", "ICE_Car"]
    candidates: List[Dict[str, Any]] = []

    for mode in modes:
        reliability = _weather_reliability_score(mode, rainfall_mm)

        if mode in ("Metro", "Bus"):
            stop_key = "nearest_metro_station" if mode == "Metro" else "nearest_bus_stop"
            o_stop = origin_stops[stop_key]
            d_stop = dest_stops[stop_key]
            first_mile = _compute_access_leg_metrics(o_stop["access_distance_km"], "auto")
            last_mile = _compute_access_leg_metrics(d_stop["access_distance_km"], "auto")
            viability = evaluate_transit_viability(
                mode=mode,
                origin_stop=o_stop,
                dest_stop=d_stop,
                direct_road_km=distance_km,
                first_mile=first_mile,
                last_mile=last_mile,
            )
            same_stop = (
                o_stop.get("stop_id") == d_stop.get("stop_id")
                or o_stop.get("stop_name") == d_stop.get("stop_name")
            )
            detour_factor = 1.12 if mode == "Metro" else URBAN_CIRCUITY_FACTOR
            trunk_km = (
                0.0
                if same_stop
                else max(haversine_distance_km(o_stop["lat"], o_stop["lon"], d_stop["lat"], d_stop["lon"]) * detour_factor, 0.8)
            )
            ef_g_km = calculate_weather_adjusted_emission_factor(
                mode=mode, speed_kmh=MODAL_PARAMS[mode]["speed_kmh"], rainfall_mm=rainfall_mm, temperature_c=temperature_c
            )
            if trunk_km > 0.0:
                trunk_co2 = (trunk_km * ef_g_km) / 1000.0
                trunk_min = (trunk_km / MODAL_PARAMS[mode]["speed_kmh"]) * 60.0 + MODAL_PARAMS[mode]["access_wait_min"]
                trunk_cost = calculate_mode_cost(mode, trunk_km)
            else:
                trunk_co2 = 0.0
                trunk_min = 0.0
                trunk_cost = 0.0

            duration_min = first_mile["duration_min"] + trunk_min + last_mile["duration_min"]
            co2_kg = round(first_mile["co2_kg"] + trunk_co2 + last_mile["co2_kg"], 3)
            cost_inr = first_mile["cost_inr"] + trunk_cost + last_mile["cost_inr"]
        else:
            duration_min = calculate_mode_duration(mode, distance_km, road_travel_min)
            ef_g_km = calculate_weather_adjusted_emission_factor(
                mode=mode, speed_kmh=car_speed_kmh, rainfall_mm=rainfall_mm, temperature_c=temperature_c
            )
            co2_kg = round((distance_km * ef_g_km) / 1000.0, 3)
            cost_inr = calculate_mode_cost(mode, distance_km)
            viability = {
                "is_viable": True,
                "viability_reason": None,
                "journey_type": "direct",
                "access_summary": "Direct door-to-door",
            }

        candidates.append({
            "mode": mode,
            "duration_min": round(duration_min, 1),
            "co2_emissions_kg": co2_kg,
            "estimated_cost_inr": round(cost_inr, 2),
            "emission_factor_g_km": ef_g_km,
            "weather_reliability_score": reliability,
            "badges": [],
            **viability,
        })

    # Normalize criteria over viable modes so impractical detours never distort scoring
    viable_pool = [c for c in candidates if c["is_viable"]] or candidates
    min_co2 = min(c["co2_emissions_kg"] for c in viable_pool)
    max_co2 = max(c["co2_emissions_kg"] for c in viable_pool)
    min_time = min(c["duration_min"] for c in viable_pool)
    max_time = max(c["duration_min"] for c in viable_pool)
    min_cost = min(c["estimated_cost_inr"] for c in viable_pool)
    max_cost = max(c["estimated_cost_inr"] for c in viable_pool)

    ice_car_ref = next(c for c in candidates if c["mode"] == "ICE_Car")

    for c in candidates:
        s_co2 = 100.0 if max_co2 == min_co2 else max(0.0, min(100.0, ((max_co2 - c["co2_emissions_kg"]) / (max_co2 - min_co2)) * 100.0))
        s_time = 100.0 if max_time == min_time else max(0.0, min(100.0, ((max_time - c["duration_min"]) / (max_time - min_time)) * 100.0))
        s_cost = 100.0 if max_cost == min_cost else max(0.0, min(100.0, ((max_cost - c["estimated_cost_inr"]) / (max_cost - min_cost)) * 100.0))

        utility = (weights["co2"] * s_co2) + (weights["time"] * s_time) + (weights["cost"] * s_cost)
        if not c["is_viable"]:
            utility = min(utility * 0.2, 15.0)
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

    _mark_pareto_frontier(viable_pool)
    for c in candidates:
        if not c["is_viable"]:
            c["is_pareto_optimal"] = False

    lowest_co2_mode = min(viable_pool, key=lambda x: x["co2_emissions_kg"])["mode"]
    fastest_mode = min(viable_pool, key=lambda x: x["duration_min"])["mode"]
    cheapest_mode = min(viable_pool, key=lambda x: x["estimated_cost_inr"])["mode"]

    # Always sort viable options above non-viable options
    candidates.sort(key=lambda x: (x["is_viable"], x["recommendation_score"]), reverse=True)
    candidates[0]["badges"].append("Best Overall")
    for c in candidates:
        if not c["is_viable"]:
            c["badges"].append("Not practical")
            continue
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
        f"{winner['duration_min']} min, {winner['co2_emissions_kg']} kg CO₂, ₹{winner['estimated_cost_inr']:.2f}."
    )
    if winner["mode"] != "ICE_Car":
        rationale += (
            f" Saves {winner['savings_vs_ice_car']['co2_saved_kg']} kg CO₂ and "
            f"₹{winner['savings_vs_ice_car']['cost_saved_inr']:.2f} compared to a private ICE car."
        )
    skipped_notes = [
        f"{c['mode']} skipped ({c['viability_reason']})"
        for c in candidates
        if not c["is_viable"] and c.get("viability_reason")
    ]
    if skipped_notes:
        rationale += " " + " ".join(skipped_notes)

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


def apply_trip_constraints(
    candidates: List[Dict[str, Any]],
    max_budget_inr: Optional[float] = None,
    max_duration_min: Optional[float] = None,
    max_co2_kg: Optional[float] = None,
    exclude_modes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Filters candidate transit modes against hard user constraints
    (budget cap, travel time ceiling, carbon ceiling, excluded modes),
    returning both feasible options and human-readable rejection reasons.
    """
    excluded_set = {m.strip() for m in (exclude_modes or [])}
    feasible: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []

    for mode_item in candidates:
        reasons: List[str] = []
        mode_name = mode_item["mode"]
        if not mode_item.get("is_viable", True):
            reasons.append(mode_item.get("viability_reason") or f"{mode_name} is not practical for this trip.")
        if mode_name in excluded_set:
            reasons.append("Excluded by commuter preference.")
        if max_budget_inr is not None and mode_item["estimated_cost_inr"] > max_budget_inr:
            reasons.append(
                f"Cost ₹{mode_item['estimated_cost_inr']} exceeds max budget ₹{max_budget_inr}."
            )
        if max_duration_min is not None and mode_item["duration_min"] > max_duration_min:
            reasons.append(
                f"Duration {mode_item['duration_min']} min exceeds max limit {max_duration_min} min."
            )
        if max_co2_kg is not None and mode_item["co2_emissions_kg"] > max_co2_kg:
            reasons.append(
                f"CO2 {mode_item['co2_emissions_kg']} kg exceeds carbon cap {max_co2_kg} kg."
            )

        if reasons:
            rejected.append({"mode": mode_name, "reasons": reasons})
        else:
            feasible.append(mode_item)

    return {"feasible": feasible, "rejected": rejected}


def compute_tradeoff_matrix(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Computes marginal trade-offs for each mode relative to the ICE private car baseline:
    - Cost delta per kg of CO2 avoided (INR/kg CO2; negative means you save money AND carbon)
    - Time delta per kg of CO2 avoided (min/kg CO2; negative means faster AND cleaner)
    """
    baseline = next((c for c in candidates if c["mode"] == "ICE_Car"), candidates[-1])
    matrix: List[Dict[str, Any]] = []
    for item in candidates:
        co2_saved = round(baseline["co2_emissions_kg"] - item["co2_emissions_kg"], 3)
        cost_delta = round(item["estimated_cost_inr"] - baseline["estimated_cost_inr"], 2)
        time_delta = round(item["duration_min"] - baseline["duration_min"], 1)

        cost_per_kg = round(cost_delta / co2_saved, 2) if co2_saved > 0.001 else None
        time_per_kg = round(time_delta / co2_saved, 2) if co2_saved > 0.001 else None

        matrix.append({
            "mode": item["mode"],
            "baseline_mode": baseline["mode"],
            "co2_saved_kg": co2_saved,
            "cost_delta_inr": cost_delta,
            "time_delta_min": time_delta,
            "inr_per_kg_co2_saved": cost_per_kg,
            "min_per_kg_co2_saved": time_per_kg,
            "is_win_win_cost_and_carbon": bool(co2_saved > 0 and cost_delta <= 0),
        })
    return matrix


def analyze_weight_sensitivity(
    candidates: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Evaluates recommendation stability across all four standard preference profiles
    (balanced, eco_first, time_first, budget_first) to determine whether the top mode
    is robust or sensitive to commuter weighting changes.
    """
    viable_candidates = [c for c in candidates if c.get("is_viable", True)] or candidates
    min_co2 = min(c["co2_emissions_kg"] for c in viable_candidates)
    max_co2 = max(c["co2_emissions_kg"] for c in viable_candidates)
    min_time = min(c["duration_min"] for c in viable_candidates)
    max_time = max(c["duration_min"] for c in viable_candidates)
    min_cost = min(c["estimated_cost_inr"] for c in viable_candidates)
    max_cost = max(c["estimated_cost_inr"] for c in viable_candidates)

    winners_by_profile: Dict[str, Dict[str, Any]] = {}
    win_counts: Dict[str, int] = {}

    for prof_name, w in PREFERENCE_PROFILES.items():
        scored: List[Dict[str, Any]] = []
        for c in viable_candidates:
            s_co2 = 100.0 if max_co2 == min_co2 else ((max_co2 - c["co2_emissions_kg"]) / (max_co2 - min_co2)) * 100.0
            s_time = 100.0 if max_time == min_time else ((max_time - c["duration_min"]) / (max_time - min_time)) * 100.0
            s_cost = 100.0 if max_cost == min_cost else ((max_cost - c["estimated_cost_inr"]) / (max_cost - min_cost)) * 100.0
            utility = round((w["co2"] * s_co2) + (w["time"] * s_time) + (w["cost"] * s_cost), 1)
            scored.append({"mode": c["mode"], "score": utility})
        scored.sort(key=lambda x: x["score"], reverse=True)
        top_mode = scored[0]["mode"]
        winners_by_profile[prof_name] = {
            "winner": top_mode,
            "score": scored[0]["score"],
            "runner_up": scored[1]["mode"] if len(scored) > 1 else None,
            "margin_over_runner_up": round(scored[0]["score"] - scored[1]["score"], 1) if len(scored) > 1 else 0.0,
        }
        win_counts[top_mode] = win_counts.get(top_mode, 0) + 1

    most_robust_mode = max(win_counts.items(), key=lambda kv: kv[1])[0]
    wins = win_counts[most_robust_mode]
    total_profiles = len(PREFERENCE_PROFILES)
    robustness_pct = round((wins / total_profiles) * 100.0, 1)

    return {
        "most_robust_mode": most_robust_mode,
        "profiles_won": wins,
        "total_profiles": total_profiles,
        "robustness_percentage": robustness_pct,
        "is_unanimous": wins == total_profiles,
        "winners_by_profile": winners_by_profile,
    }


def recommend_with_constraints(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    departure_time: Optional[datetime] = None,
    rainfall_mm: float = 0.0,
    temperature_c: float = 26.0,
    preference: str = "balanced",
    custom_weights: Optional[Dict[str, float]] = None,
    max_budget_inr: Optional[float] = None,
    max_duration_min: Optional[float] = None,
    max_co2_kg: Optional[float] = None,
    exclude_modes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Runs full MCDA evaluation with hard constraint filtering, marginal trade-off matrix,
    and cross-profile sensitivity robustness analysis.
    """
    base = recommend_optimal_transit_mode(
        origin_lat=origin_lat,
        origin_lon=origin_lon,
        dest_lat=dest_lat,
        dest_lon=dest_lon,
        departure_time=departure_time,
        rainfall_mm=rainfall_mm,
        temperature_c=temperature_c,
        preference=preference,
        custom_weights=custom_weights,
    )
    candidates = base["ranked_recommendations"]
    constraint_result = apply_trip_constraints(
        candidates=candidates,
        max_budget_inr=max_budget_inr,
        max_duration_min=max_duration_min,
        max_co2_kg=max_co2_kg,
        exclude_modes=exclude_modes,
    )
    feasible = constraint_result["feasible"]
    tradeoffs = compute_tradeoff_matrix(candidates)
    sensitivity = analyze_weight_sensitivity(candidates)

    constraints_satisfied = len(feasible) > 0
    selected_mode = feasible[0]["mode"] if constraints_satisfied else None

    return {
        "distance_km": base["distance_km"],
        "preference": base["preference"],
        "weights_used": base["weights_used"],
        "constraints_applied": {
            "max_budget_inr": max_budget_inr,
            "max_duration_min": max_duration_min,
            "max_co2_kg": max_co2_kg,
            "exclude_modes": exclude_modes or [],
        },
        "constraints_satisfied": constraints_satisfied,
        "recommended_feasible_mode": selected_mode,
        "feasible_recommendations": feasible,
        "rejected_modes": constraint_result["rejected"],
        "tradeoff_matrix": tradeoffs,
        "sensitivity_analysis": sensitivity,
        "prophet_2h_summary": base["prophet_2h_summary"],
    }


def evaluate_departure_window_matrix(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    start_time: Optional[datetime] = None,
    rainfall_mm: float = 0.0,
    temperature_c: float = 26.0,
    preference: str = "balanced",
    custom_weights: Optional[Dict[str, float]] = None,
    offsets_minutes: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """
    Jointly optimizes (transit_mode, departure_offset) across Prophet's 2-hour horizon
    using time, cost, and ARAI CO2 criteria so commuters know both HOW and WHEN to depart.
    """
    weights = resolve_criteria_weights(preference=preference, custom_weights=custom_weights)
    base_dt = start_time or datetime.now()
    offsets = offsets_minutes or [0, 30, 60, 90]

    road_info = get_road_distance_km(origin_lat, origin_lon, dest_lat, dest_lon, use_external_osrm=False)
    distance_km = road_info["road_distance_km"]
    prophet_2h = forecast_traffic_2h(
        lat=origin_lat, lon=origin_lon, start_time=base_dt, rainfall_mm=rainfall_mm, steps=8, step_minutes=15
    )

    # Index Prophet series by offset minutes
    series_by_offset = {p["step_minutes"]: p for p in prophet_2h["forecast_series"]}

    combos: List[Dict[str, Any]] = []
    for offset in offsets:
        slot_dt = base_dt + timedelta(minutes=offset)
        slot_key = min(series_by_offset.keys(), key=lambda k: abs(k - offset))
        slot_forecast = series_by_offset[slot_key]

        road_speed_kmh = slot_forecast["predicted_speed_kmh"]
        road_duration_min = max(round((distance_km / max(road_speed_kmh, 5.0)) * 60.0, 1), 4.0)

        for mode in ("Metro", "Bus", "EV", "ICE_Car"):
            dur = calculate_mode_duration(mode, distance_km, road_duration_min)
            spd = road_speed_kmh if mode in ("ICE_Car", "EV") else MODAL_PARAMS[mode]["speed_kmh"]
            ef = calculate_weather_adjusted_emission_factor(
                mode=mode, speed_kmh=spd, rainfall_mm=rainfall_mm, temperature_c=temperature_c
            )
            co2_kg = round((distance_km * ef) / 1000.0, 3)
            cost_inr = calculate_mode_cost(mode, distance_km)

            combos.append({
                "mode": mode,
                "offset_minutes": offset,
                "departure_timestamp": slot_dt.isoformat(),
                "predicted_congestion_index": slot_forecast["predicted_congestion_index"],
                "duration_min": round(dur, 1),
                "co2_emissions_kg": co2_kg,
                "estimated_cost_inr": round(cost_inr, 2),
                "weather_reliability_score": _weather_reliability_score(mode, rainfall_mm),
            })

    min_co2 = min(c["co2_emissions_kg"] for c in combos)
    max_co2 = max(c["co2_emissions_kg"] for c in combos)
    min_time = min(c["duration_min"] for c in combos)
    max_time = max(c["duration_min"] for c in combos)
    min_cost = min(c["estimated_cost_inr"] for c in combos)
    max_cost = max(c["estimated_cost_inr"] for c in combos)

    for c in combos:
        s_co2 = 100.0 if max_co2 == min_co2 else ((max_co2 - c["co2_emissions_kg"]) / (max_co2 - min_co2)) * 100.0
        s_time = 100.0 if max_time == min_time else ((max_time - c["duration_min"]) / (max_time - min_time)) * 100.0
        s_cost = 100.0 if max_cost == min_cost else ((max_cost - c["estimated_cost_inr"]) / (max_cost - min_cost)) * 100.0
        c["joint_score"] = round(
            (weights["co2"] * s_co2) + (weights["time"] * s_time) + (weights["cost"] * s_cost), 1
        )

    combos.sort(key=lambda x: x["joint_score"], reverse=True)
    best = combos[0]
    best_road = next((c for c in combos if c["mode"] in ("ICE_Car", "EV")), best)

    return {
        "distance_km": distance_km,
        "corridor_area": prophet_2h["corridor_area"],
        "preference": preference,
        "weights_used": weights,
        "optimal_plan": best,
        "best_road_departure_slot": best_road,
        "evaluated_combinations_count": len(combos),
        "top_plans": combos[:6],
        "full_matrix": combos,
    }
