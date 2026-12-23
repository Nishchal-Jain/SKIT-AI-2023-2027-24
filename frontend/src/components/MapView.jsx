import { useEffect } from 'react';
import { MapContainer, TileLayer, Polyline, CircleMarker, Popup, Tooltip, useMap } from 'react-leaflet';
import { LEVELS } from '../services/traffic';

function Fit({ positions }) {
  const map = useMap();
  useEffect(() => {
    if (positions) map.fitBounds(positions, { padding: [40, 40] });
  }, [map, positions]);
  return null;
}

export default function MapView({ route, segments }) {
  const line = route?.positions;
  return (
    <div className="map">
      <MapContainer center={[12.9716, 77.5946]} zoom={12}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {line && <Polyline positions={line} pathOptions={{ color: '#fff', weight: 11 }} />}
        {(segments || (line ? [{ positions: line, level: 'unknown' }] : [])).map((s, i) => (
          <Polyline key={`${i}-${s.level}`} positions={s.positions}
            pathOptions={{ color: LEVELS[s.level].color, weight: 7 }}>
            <Popup>
              <b>{LEVELS[s.level].label}</b>
              {s.area && <><br />{s.area} corridor<br />About {s.speed} km/h, congestion {s.index}</>}
            </Popup>
          </Polyline>
        ))}
        {line && [[line[0], 'Start'], [line.at(-1), 'End']].map(([pos, text]) => (
          <CircleMarker key={text} center={pos} radius={8}
            pathOptions={{ color: '#14231f', fillColor: '#fff', fillOpacity: 1, weight: 4 }}>
            <Tooltip>{text}</Tooltip>
          </CircleMarker>
        ))}
        <Fit positions={line} />
      </MapContainer>
      <div className="legend">
        {['low', 'mid', 'high'].map((k) => (
          <span key={k}><i style={{ background: LEVELS[k].color }} />{LEVELS[k].label}</span>
        ))}
      </div>
    </div>
  );
}