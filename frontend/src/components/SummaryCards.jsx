export default function SummaryCards({ route, weather, modes }) {
  const list = modes?.ranked_recommendations;
  const best = list?.find((m) => m.mode === modes.recommended_mode);
  const cards = [
    ['Road distance', route ? `${route.km.toFixed(1)} km` : '—'],
    ['Recommended', best ? best.mode.replace('ICE_Car', 'Petrol car') : '—'],
    ['CO₂ saved against car', best ? `${best.savings_vs_ice_car.co2_saved_kg} kg` : '—'],
    ['Weather at start', weather ? `${Math.round(weather.temperature_c)}°C, ${weather.condition}` : '—'],
  ];
  return (
    <dl className="summary">
      {cards.map(([label, value]) => (
        <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
      ))}
    </dl>
  );
}