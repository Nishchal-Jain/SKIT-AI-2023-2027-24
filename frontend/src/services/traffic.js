import { getForecast } from './api';

export const LEVELS = {
  low: { label: 'Free flow', color: '#14875a' },
  mid: { label: 'Moderate', color: '#e0a100' },
  high: { label: 'Heavy', color: '#d33f3f' },
  unknown: { label: 'No forecast', color: '#66756f' },
};

// Congestion index from the backend's Prophet model (about 12 to 99).
const levelFor = (index) => (index < 55 ? 'low' : index < 80 ? 'mid' : 'high');

// Cuts the road route into up to 6 pieces and asks the backend about each midpoint.
export async function colorRoute({ positions, km }, departure, rainfall) {
  const count = Math.min(6, Math.max(1, Math.ceil(km / 2.5)));
  const size = Math.ceil((positions.length - 1) / count);
  const pieces = [];
  for (let i = 0; i < positions.length - 1; i += size) pieces.push(positions.slice(i, i + size + 1));

  return Promise.all(pieces.map(async (piece) => {
    const [lat, lng] = piece[Math.floor(piece.length / 2)];
    try {
      const f = await getForecast({ lat, lng }, departure, rainfall);
      const now = f.forecast_series[0];
      return {
        positions: piece, level: levelFor(now.predicted_congestion_index),
        area: f.corridor_area, index: now.predicted_congestion_index, speed: now.predicted_speed_kmh,
      };
    } catch {
      return { positions: piece, level: 'unknown' };
    }
  }));
}