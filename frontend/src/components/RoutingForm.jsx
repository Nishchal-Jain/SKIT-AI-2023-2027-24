import { useEffect, useState } from 'react';
import { ArrowUpDown } from 'lucide-react';
import { searchPlaces } from '../services/osm';

function PlaceInput({ id, name, label, place, onSelect }) {
  const [text, setText] = useState(place?.name || '');
  const [items, setItems] = useState([]);
  const [active, setActive] = useState(0);
  const [note, setNote] = useState('');

  useEffect(() => {
    if (place || text.trim().length < 3) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setNote('Searching…');
      try {
        const found = await searchPlaces(text.trim(), controller.signal);
        setItems(found);
        setActive(0);
        setNote(found.length ? '' : 'No match in Bengaluru. Try a nearby landmark.');
      } catch (e) {
        if (e.name !== 'AbortError') setNote('Search failed. Check your connection.');
      }
    }, 400);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [text, place]);

  function choose(item) {
    setText(item.name);
    setItems([]);
    setNote('');
    onSelect(item);
  }

  function onKeyDown(e) {
    if (!items.length) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((active + 1) % items.length); }
    if (e.key === 'ArrowUp') { e.preventDefault(); setActive((active - 1 + items.length) % items.length); }
    if (e.key === 'Enter') { e.preventDefault(); choose(items[active]); }
    if (e.key === 'Escape') setItems([]);
  }

  return (
    <label className="field">
      {label}
      <input
        id={id}
        name={name}
        value={text}
        autoComplete="off"
        placeholder={label === 'From' ? 'Majestic' : 'Indiranagar'}
        onKeyDown={onKeyDown}
        onChange={(e) => { setText(e.target.value); setItems([]); setNote(''); onSelect(null); }}
      />
      {note && <small>{note}</small>}
      {items.length > 0 && (
        <ul className="suggestions">
          {items.map((item, i) => (
            <li key={item.id}>
              <button type="button" className={i === active ? 'active' : ''}
                onMouseDown={(e) => e.preventDefault()} onClick={() => choose(item)}>
                <b>{item.name}</b><span>{item.detail}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </label>
  );
}

// Local time without "Z": the backend reads the hour as given to decide peak traffic.
const localNow = () => {
  const d = new Date();
  return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

export default function RoutingForm({ loading, onPlan }) {
  const [from, setFrom] = useState(null);
  const [to, setTo] = useState(null);
  const [when, setWhen] = useState(localNow);
  const [preference, setPreference] = useState('balanced');
  const [swaps, setSwaps] = useState(0);
  const [error, setError] = useState('');

  function submit(e) {
    e.preventDefault();
    if (!from || !to) return setError('Pick both places from the suggestions.');
    if (from.lat === to.lat && from.lng === to.lng) return setError('Choose two different places.');
    setError('');
    onPlan({ from, to, departure: `${when}:00`, preference });
  }

  return (
    <form className="form" onSubmit={submit}>
      <h1>Plan a greener trip across Bengaluru</h1>
      <PlaceInput key={`from-${swaps}`} id="route-origin" name="origin" label="From" place={from} onSelect={setFrom} />
      <button type="button" className="swap" aria-label="Swap places"
        onClick={() => { setFrom(to); setTo(from); setSwaps(swaps + 1); }}>
        <ArrowUpDown size={16} />
      </button>
      <PlaceInput key={`to-${swaps}`} id="route-destination" name="destination" label="To" place={to} onSelect={setTo} />
      <label className="field">
        Leave at
        <input id="departure-time" name="departure_time" type="datetime-local" required value={when} onChange={(e) => setWhen(e.target.value)} />
      </label>
      <label className="field">
        What matters most
        <select id="travel-preference" name="preference" value={preference} onChange={(e) => setPreference(e.target.value)}>
          <option value="balanced">A balance of all three</option>
          <option value="eco_first">Lowest CO₂</option>
          <option value="time_first">Shortest time</option>
          <option value="budget_first">Lowest cost</option>
        </select>
      </label>
      <button className="primary" disabled={loading}>{loading ? 'Comparing…' : 'Compare options'}</button>
      {error && <p role="alert" className="error">{error}</p>}
    </form>
  );
}