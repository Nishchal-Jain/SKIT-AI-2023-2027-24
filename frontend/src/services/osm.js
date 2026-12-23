// Photon supports search-as-you-type (Nominatim's usage policy does not allow autocomplete).
export async function searchPlaces(query, signal) {
  const params = new URLSearchParams({ q: query, limit: '6', lang: 'en', bbox: '77.35,12.75,77.85,13.20' });
  const res = await fetch(`https://photon.komoot.io/api/?${params}`, { signal });
  if (!res.ok) throw new Error('Location search failed');
  const { features = [] } = await res.json();
  return features.map(({ properties: p, geometry }, i) => ({
    id: `${p.osm_type}-${p.osm_id}-${i}`,
    name: p.name || p.street || 'Unnamed place',
    detail: [...new Set([p.street, p.district, p.city])].filter(Boolean).join(', '),
    lat: geometry.coordinates[1],
    lng: geometry.coordinates[0],
  }));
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