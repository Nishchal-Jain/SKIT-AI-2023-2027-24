import { Train, Bus, Zap, Car } from 'lucide-react';

const MODES = {
  Metro: ['Metro', Train, '#7b3f98'],
  Bus: ['Bus', Bus, '#1f6fb2'],
  EV: ['Electric car', Zap, '#14875a'],
  ICE_Car: ['Petrol car', Car, '#8a4b2a'],
};

export default function ModalComparison({ data, stops }) {
  if (!data) return <p className="empty">Choose two places to compare Metro, bus, electric car and petrol car.</p>;
  const max = Math.max(...data.ranked_recommendations.map((m) => m.co2_emissions_kg), 0.001);
  const station = { Metro: 'nearest_metro_station', Bus: 'nearest_bus_stop' };

  return (
    <>
      <p>{data.decision_rationale}</p>
      <p className="advice">{data.departure_timing_advice}</p>
      <div className="modes">
        {data.ranked_recommendations.map((m) => {
          const [name, Icon, color] = MODES[m.mode];
          const key = station[m.mode];
          return (
            <article key={m.mode} className={m.mode === data.recommended_mode ? 'best' : ''} style={{ '--line': color }}>
              <h3><Icon size={20} /> {name}</h3>
              <p className="badges">{m.badges.map((b) => <span key={b}>{b}</span>)}</p>
              <p className="co2"><strong>{m.co2_emissions_kg}</strong> kg CO₂</p>
              <div className="bar"><i style={{ width: `${(m.co2_emissions_kg / max) * 100}%` }} /></div>
              <p>{m.duration_min} min, ₹{m.estimated_cost_inr}</p>
              <p className="muted">Score {m.recommendation_score} of 100</p>
              {key && stops?.from && stops?.to && (
                <p className="muted">
                  {stops.from[key].stop_name} ({stops.from[key].access_distance_km} km away) to {stops.to[key].stop_name}
                </p>
              )}
            </article>
          );
        })}
      </div>
    </>
  );
}