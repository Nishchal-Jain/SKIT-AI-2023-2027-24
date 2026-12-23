import { useState } from 'react';
import Header from './components/Header';
import RoutingForm from './components/RoutingForm';
import MapView from './components/MapView';
import SummaryCards from './components/SummaryCards';
import ModalComparison from './components/ModalComparison';
import { getModes, getStops, getWeather } from './services/api';
import { fetchRoadRoute } from './services/osm';
import { colorRoute } from './services/traffic';
import './App.css';

const point = ({ lat, lng }) => ({ lat, lng });

export default function App() {
  const [trip, setTrip] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function plan({ from, to, departure, preference }) {
    const origin = point(from);
    const destination = point(to);
    setLoading(true);
    setError('');
    setTrip({});
    try {
      const route = await fetchRoadRoute(origin, destination);
      setTrip({ route });

      const weather = await getWeather(origin, destination, departure).catch(() => null);
      const [modes, segments, fromStops, toStops] = await Promise.all([
        getModes({
          origin, destination, preference, departure_time: departure,
          rainfall_mm: weather?.rainfall_mm, temperature_c: weather?.temperature_c,
        }),
        colorRoute(route, departure, weather?.rainfall_mm),
        getStops(origin).catch(() => null),
        getStops(destination).catch(() => null),
      ]);
      setTrip({ route, weather, modes, segments, stops: { from: fromStops, to: toStops } });
    } catch (e) {
      setError(e.code === 'ERR_NETWORK'
        ? 'Cannot reach the backend. Start it on port 8000 and try again.'
        : e.response?.data?.detail?.toString() || e.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <Header />
      <main>
        <section id="planner" className="planner">
          <RoutingForm loading={loading} onPlan={plan} />
          <MapView route={trip.route} segments={trip.segments} />
        </section>
        {error && <p role="alert" className="error">{error}</p>}
        <SummaryCards {...trip} />
        <section id="comparison" aria-live="polite">
          <h2>Compare your options</h2>
          <ModalComparison data={trip.modes} stops={trip.stops} />
        </section>
      </main>
    </>
  );
}