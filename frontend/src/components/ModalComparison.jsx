import { Train, Bus, Zap, Car, Leaf, Clock3, CloudSun, Wallet } from 'lucide-react';

const MODES = {
  Metro: ['Metro', Train, '#7b3f98'],
  Bus: ['Bus', Bus, '#1f6fb2'],
  EV: ['Electric car', Zap, '#14875a'],
  ICE_Car: ['Petrol car', Car, '#8a4b2a'],
};

const JOURNEY_LABELS = {
  direct: 'Direct',
  metro_walk: 'Walk + Metro',
  bus_walk: 'Walk + Bus',
  hybrid_auto_metro: 'Auto + Metro',
  hybrid_auto_bus: 'Auto + Bus',
  not_practical: 'Not practical',
};

const currency = (value) => {
  const amount = Number(value ?? 0);
  if (!Number.isFinite(amount)) return '—';
  return `${amount < 0 ? '-' : ''}₹${Math.abs(amount).toFixed(2)}`;
};

const number = (value, digits = 2) => {
  if (value === null || value === undefined || value === '') return '—';
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(digits) : '—';
};

const formatStopDistance = (distanceKm) => {
  const km = Number(distanceKm);
  if (!Number.isFinite(km)) return 'distance unavailable';
  return km < 0.005 ? 'Right at station' : `${km.toFixed(2)} km away`;
};

export default function ModalComparison({ data, stops }) {
  if (!data?.ranked_recommendations?.length) {
    return <p className="empty">Choose two places to compare Metro, bus, electric car and petrol car.</p>;
  }

  const recommendations = data.ranked_recommendations;
  const max = Math.max(...recommendations.map((mode) => Number(mode.co2_emissions_kg) || 0), 0.001);

  return (
    <>
      {data.decision_rationale && <p>{data.decision_rationale}</p>}
      {data.departure_timing_advice && <p className="advice">{data.departure_timing_advice}</p>}
      <div className="modes">
        {recommendations.map((mode) => {
          const [name, Icon, color] = MODES[mode.mode] || [mode.mode, Car, '#64748b'];
          const viable = mode.is_viable !== false;
          const savings = mode.savings_vs_ice_car || {};
          const ecologicalOffset = savings.ecological_offset || {};
          const isBest = viable && mode.mode === data.recommended_mode;
          const accessMode = mode.mode === 'Metro' || mode.mode === 'Bus';
          const stopKey = mode.mode === 'Metro' ? 'nearest_metro_station' : 'nearest_bus_stop';
          const originStop = accessMode ? stops?.from?.[stopKey] : null;
          const destinationStop = accessMode ? stops?.to?.[stopKey] : null;
          const journeyLabel = mode.journey_type ? JOURNEY_LABELS[mode.journey_type] : null;

          return (
            <article
              key={mode.mode}
              className={`${isBest ? 'best ' : ''}${!viable ? 'not-viable' : ''}`.trim()}
              style={{ '--line': color }}
              aria-label={`${name}${viable ? '' : ', not practical for this trip'}`}
            >
              <div className="mode-heading">
                <h3><Icon size={20} aria-hidden="true" /> {name}</h3>
                {!viable && <span className="viability-tag">Not practical</span>}
                {isBest && <span className="best-tag">Recommended</span>}
              </div>

              {Array.isArray(mode.badges) && mode.badges.length > 0 && (
                <p className="badges">{mode.badges.map((badge) => <span key={badge}>{badge}</span>)}</p>
              )}

              {!viable && mode.viability_reason && (
                <p className="viability-reason" role="note">{mode.viability_reason}</p>
              )}

              <p className="co2"><strong>{number(mode.co2_emissions_kg, 3)}</strong> kg CO₂</p>
              <div className="bar" aria-label={`Relative emissions ${Math.round(((Number(mode.co2_emissions_kg) || 0) / max) * 100)} percent`}>
                <i style={{ width: `${Math.min(100, ((Number(mode.co2_emissions_kg) || 0) / max) * 100)}%` }} />
              </div>
              <p className="mode-cost-time">
                <Clock3 size={15} /> {number(mode.duration_min, 1)} min
                <span>·</span>
                <Wallet size={15} /> {currency(mode.estimated_cost_inr)}
              </p>

              {accessMode && (mode.access_summary || originStop || destinationStop) && (
                <div className="access-summary">
                  <div className="access-header">
                    <span className="detail-label">Door-to-door access</span>
                    {journeyLabel && viable && <span className="journey-type">{journeyLabel}</span>}
                  </div>
                  {mode.access_summary && <p>{mode.access_summary}</p>}
                  {(originStop || destinationStop) && (
                    <p className="station-access">
                      {originStop && <span>From: {originStop.stop_name} ({formatStopDistance(originStop.access_distance_km)})</span>}
                      {destinationStop && <span>To: {destinationStop.stop_name} ({formatStopDistance(destinationStop.access_distance_km)})</span>}
                    </p>
                  )}
                </div>
              )}

              <div className="mode-details">
                <p><Leaf size={15} /> <span>CO₂ saved vs petrol car</span> <strong>{number(savings.co2_saved_kg, 3)} kg</strong></p>
                <p><Wallet size={15} /> <span>Cost saved vs petrol car</span> <strong>{currency(savings.cost_saved_inr)}</strong></p>
                {ecologicalOffset.tree_days_equivalent != null && (
                  <p><Leaf size={15} /> <span>Tree-days equivalent</span> <strong>{number(ecologicalOffset.tree_days_equivalent, 1)} days</strong></p>
                )}
                {mode.weather_reliability_score != null && (
                  <p><CloudSun size={15} /> <span>Weather reliability</span> <strong>{number(mode.weather_reliability_score, 1)}/100</strong></p>
                )}
              </div>
              <p className="muted score">Recommendation score: {number(mode.recommendation_score, 1)}/100</p>
            </article>
          );
        })}
      </div>
    </>
  );
}