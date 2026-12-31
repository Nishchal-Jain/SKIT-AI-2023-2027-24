from datetime import datetime
import pytest

from app.services.recommendation_engine import (
    analyze_weight_sensitivity,
    apply_trip_constraints,
    compute_tradeoff_matrix,
    evaluate_departure_window_matrix,
    recommend_optimal_transit_mode,
    recommend_with_constraints,
    resolve_criteria_weights,
)


def test_resolve_criteria_weights_presets_and_custom():
    bal = resolve_criteria_weights("balanced")
    assert pytest.approx(sum(bal.values()), rel=1e-4) == 1.0

    custom = resolve_criteria_weights("custom", {"co2": 2.0, "time": 1.0, "cost": 1.0})
    assert custom == {"co2": 0.5, "time": 0.25, "cost": 0.25}

    with pytest.raises(ValueError):
        resolve_criteria_weights("unknown_preset")


def test_mcda_recommendation_ranks_modes_and_pareto_frontier():
    res = recommend_optimal_transit_mode(
        origin_lat=12.9784,
        origin_lon=77.6408,
        dest_lat=12.9279,
        dest_lon=77.6271,
        departure_time=datetime(2026, 12, 16, 9, 0, 0),
        rainfall_mm=6.0,
        preference="eco_first",
    )

    assert res["recommended_mode"] in ("Metro", "Bus")
    ranked = res["ranked_recommendations"]
    assert len(ranked) == 4
    assert "Best Overall" in ranked[0]["badges"]

    # Scores strictly descending
    scores = [r["recommendation_score"] for r in ranked]
    assert scores == sorted(scores, reverse=True)

    # At least Metro or Bus must lie on Pareto frontier
    pareto_modes = {r["mode"] for r in ranked if r["is_pareto_optimal"]}
    assert len(pareto_modes) >= 1
    assert "ICE_Car" not in pareto_modes or len(pareto_modes) > 1


def test_mcda_preference_changes_weighting_and_rationale():
    budget = recommend_optimal_transit_mode(
        origin_lat=12.9716,
        origin_lon=77.5946,
        dest_lat=12.9698,
        dest_lon=77.7499,
        preference="budget_first",
    )
    assert budget["weights_used"]["cost"] > budget["weights_used"]["co2"]
    assert "decision_rationale" in budget
    assert "prophet_2h_summary" in budget


def test_constraint_filtering_and_rejection_reasons():
    res = recommend_with_constraints(
        origin_lat=12.9784,
        origin_lon=77.6408,
        dest_lat=12.9279,
        dest_lon=77.6271,
        departure_time=datetime(2026, 12, 24, 9, 0, 0),
        max_budget_inr=40.0,
        max_co2_kg=0.5,
        exclude_modes=["ICE_Car"],
    )
    assert res["constraints_satisfied"] is True
    assert res["recommended_feasible_mode"] in ("Metro", "Bus")
    rejected_names = {r["mode"] for r in res["rejected_modes"]}
    assert "ICE_Car" in rejected_names
    for item in res["rejected_modes"]:
        assert len(item["reasons"]) >= 1


def test_tradeoff_matrix_and_weight_sensitivity():
    res = recommend_with_constraints(
        origin_lat=12.9716,
        origin_lon=77.5946,
        dest_lat=12.9352,
        dest_lon=77.6245,
        departure_time=datetime(2026, 12, 24, 18, 0, 0),
        rainfall_mm=5.0,
    )
    matrix = {m["mode"]: m for m in res["tradeoff_matrix"]}
    assert len(matrix) == 4
    # For MG Road -> Koramangala, Bus is genuinely cheaper & lower CO2 (Metro+Auto costs more than car)
    assert matrix["Bus"]["is_win_win_cost_and_carbon"] is True
    assert matrix["Bus"]["co2_saved_kg"] > 0
    assert matrix["Metro"]["co2_saved_kg"] > 0

    sens = res["sensitivity_analysis"]
    assert sens["total_profiles"] == 4
    assert 0.0 < sens["robustness_percentage"] <= 100.0
    assert set(sens["winners_by_profile"].keys()) == {"balanced", "eco_first", "time_first", "budget_first"}


def test_departure_window_matrix_joint_optimizer():
    res = evaluate_departure_window_matrix(
        origin_lat=12.9784,
        origin_lon=77.6408,
        dest_lat=12.9698,
        dest_lon=77.7499,
        start_time=datetime(2026, 12, 31, 17, 30, 0),
        rainfall_mm=2.0,
        preference="balanced",
    )
    assert res["evaluated_combinations_count"] == 16  # 4 offsets x 4 modes
    assert len(res["top_plans"]) == 6
    scores = [p["joint_score"] for p in res["full_matrix"]]
    assert scores == sorted(scores, reverse=True)
    assert res["optimal_plan"]["mode"] in ("Metro", "Bus", "EV", "ICE_Car")
    assert res["best_road_departure_slot"]["mode"] in ("EV", "ICE_Car")


def test_hbr_layout_to_kalyan_nagar_excludes_metro_from_winning():
    # Both ends snap to Baiyappanahalli Metro (~4.35-5.47 km away) for a ~1.5 km trip
    for pref in ("balanced", "eco_first", "time_first", "budget_first"):
        res = recommend_optimal_transit_mode(
            origin_lat=13.0359,
            origin_lon=77.6323,
            dest_lat=13.0280,
            dest_lon=77.6400,
            departure_time=datetime(2026, 12, 31, 17, 15, 0),
            preference=pref,
        )
        assert res["recommended_mode"] != "Metro"
        metro = next(m for m in res["ranked_recommendations"] if m["mode"] == "Metro")
        assert metro["is_viable"] is False
        assert "Not practical" in metro["badges"]
        assert metro["journey_type"] == "not_practical"


def test_majestic_to_indiranagar_keeps_metro_viable_and_top_ranked():
    res = recommend_optimal_transit_mode(
        origin_lat=12.9757,
        origin_lon=77.5728,
        dest_lat=12.9784,
        dest_lon=77.6408,
        departure_time=datetime(2026, 12, 31, 17, 15, 0),
        preference="balanced",
    )
    assert res["recommended_mode"] == "Metro"
    metro = next(m for m in res["ranked_recommendations"] if m["mode"] == "Metro")
    assert metro["is_viable"] is True
    assert "Best Overall" in metro["badges"]
    assert "Metro" in metro["access_summary"]


