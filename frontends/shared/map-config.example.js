/**
 * ResQAnBeeX Operational Map View — Config Template
 *
 * Copy this file to `map-config.js` in the same directory (do NOT commit map-config.js)
 * and adjust URLs to match your deployment.
 */
window.MAP_CONFIG = {
  s1ApiBase: "http://localhost:18001",
  s9ApiBase: "http://localhost:18009",
  s6ApiBase: "http://localhost:18006",
  s3ApiBase: "http://localhost:18003",
  s1WsUrl: "ws://localhost:18001/ws/incidents",
  tileUrl: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
  tileAttribution: "© OpenStreetMap contributors",
  refreshMs: 5000,
  mapCenter: [20.5937, 78.9629], // India center
  mapZoom: 5,
  maxIncidents: 500,
  maxMissions: 200,
  fetchTimeoutMs: 30000,
};
