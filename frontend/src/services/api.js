import axios from 'axios';

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1',
  timeout: 20000,
});
const post = (url, body) => api.post(url, body).then((r) => r.data);

export const getWeather = (origin, destination, departure) =>
  post('/recommend-route', { origin, destination, intended_departure: departure }).then((d) => d.weather);

export const getModes = (body) => post('/recommend-optimal-mode', body);

export const getStops = ({ lat, lng }) =>
  api.get('/transit-stops/nearest', { params: { lat, lng } }).then((r) => r.data);

export const getForecast = ({ lat, lng }, startTime, rainfall) =>
  post('/forecast-traffic', {
    latitude: lat, longitude: lng, start_time: startTime,
    rainfall_mm: rainfall, steps: 2,
  });