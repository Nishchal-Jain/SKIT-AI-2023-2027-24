// Photon supports search-as-you-type (Nominatim's usage policy does not allow autocomplete).
export async function searchPlaces(query, signal) {
  const params = new URLSearchParams({ q: query, limit: '6', lang: 'en', bbox: '77.35,12.75,77.85,13.20' });
  const res = await fetch(`https://photon.komoot.io/api/?${params}`, { signal });
  if (!res.ok) throw new Error('Location search failed');
  const { features = [] } = await res.json();
  const seen = new Set();
  return features.reduce((places, { properties: p, geometry }) => {
    const name = p.name || p.street || 'Unnamed place';
    const detail = [...new Set([p.street, p.district, p.city])].filter(Boolean).join(', ');
    const lat = geometry.coordinates[1];
    const lng = geometry.coordinates[0];
    // Photon can return the same place through multiple OSM feature matches.
    const identity = `${name.trim().toLocaleLowerCase()}|${detail.trim().toLocaleLowerCase()}|${lat.toFixed(5)}|${lng.toFixed(5)}`;
    if (seen.has(identity)) return places;
    seen.add(identity);
    places.push({ id: `${p.osm_type || 'place'}-${p.osm_id || identity}`, name, detail, lat, lng });
    return places;
  }, []);
}

export async function fetchRoadRoute(a, b) {
  const res = await fetch(
    `https://router.project-osrm.org/route/v1/driving/${a.lng},${a.lat};${b.lng},${b.lat}?overview=full&geometries=geojson`,
  );
  const data = await res.json();
  if (data.code !== 'Ok') throw new Error('No road route found between these places.');
  const route = data.routes[0];
  return {
    km: route.distance / 1000,
    positions: route.geometry.coordinates.map(([lng, lat]) => [lat, lng]),
  };
}