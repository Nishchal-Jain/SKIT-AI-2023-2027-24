# EcoRoute AI: Frontend

Frontend of the AI-Based Smart Sustainable Transport Optimization System (SKIT/AI/2023-2027/24).
It helps commuters in Bengaluru compare Metro, bus, electric car and petrol car before they travel.

**Frontend developer:** Tanvi Sharma

## Features

- Location search limited to Bengaluru, with keyboard support and swap
- Road route and distance on an interactive map
- Route coloured by forecast congestion (green, yellow, red)
- Comparison of CO₂, time and cost for four modes
- Nearest Metro station and bus stop
- Summary cards for distance, recommendation, CO₂ saved and weather
- Light and dark mode
- Responsive layout for mobile and desktop

## Tech stack

React, Vite, Leaflet (React Leaflet), Axios, Lucide icons, Tailwind CSS and custom CSS.

## Run locally

Start the backend first (port 8000), then:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173.

To use a different backend address, create `frontend/.env`:

```env
VITE_API_URL=http://localhost:8000/api/v1
```

## Folder structure

```text
src/
├── components/   Header, RoutingForm, MapView, SummaryCards, ModalComparison, ShapChart
├── services/     api.js (backend), osm.js (search and routing), traffic.js (route colours)
├── App.jsx
├── App.css
├── index.css
└── main.jsx
```

## APIs used

| API | Purpose |
|---|---|
| `POST /recommend-route` | Weather at the start point |
| `POST /recommend-optimal-mode` | Mode comparison and recommendation |
| `POST /forecast-traffic` | Route colours |
| `GET /transit-stops/nearest` | Nearest station and bus stop |
| Photon | Location search |
| OSRM | Road route |

## Progress (Form 2)

| Task | Period | Status |
|---|---|---|
| Dashboard layout, OSRM route, map, search | 10 Aug to 31 Oct 2026 | Implemented |
| Traffic polylines | 1 Nov to 5 Dec 2026 | Implemented |
| Mode comparison cards | 6 Dec 2026 to 2 Jan 2027 | Implemented |
| 2-hour traffic charts | 3 Jan to 6 Feb 2027 | Pending |
| SHAP charts | 7 to 25 Feb 2027 | Pending |
| Integration and deployment | 26 Feb to 6 Mar 2027 | Pending |

## Limitations

- Route colours are estimates from five monitored areas, not live street-level traffic.
- Comparison distance is estimated by the backend and may differ from the map distance.