import "leaflet/dist/leaflet.css";
import { useEffect } from "react";
import { CircleMarker, MapContainer, Popup, TileLayer, useMap, useMapEvents } from "react-leaflet";
import { Link } from "react-router-dom";
import type { Report } from "../api/types";
import { labels } from "./ui";

type Point = [number, number];
const INDIA: Point = [22.6, 79];

const Tiles = () => (
  <TileLayer
    url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    maxZoom={19}
    attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  />
);

function Fit({ points }: { points: Point[] }) {
  const map = useMap();
  const key = JSON.stringify(points);
  useEffect(() => {
    if (points.length) map.fitBounds(points, { padding: [30, 30], maxZoom: 16 });
    // `key` stands in for `points`, whose identity changes on every render.
  }, [map, key]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

export default function ReportMap({ reports }: { reports: Report[] }) {
  const located = reports.filter((r) => r.latitude !== null && r.longitude !== null);
  const points = located.map((r): Point => [r.latitude!, r.longitude!]);
  return (
    <MapContainer center={points[0] ?? INDIA} zoom={points.length ? 13 : 4} className="map">
      <Tiles />
      <Fit points={points} />
      {located.map((r, i) => (
        <CircleMarker
          key={r.id}
          center={points[i]}
          radius={8}
          pathOptions={{
            color: "#ffffff", weight: 2, fillOpacity: 0.9,
            fillColor: r.status === "resolved" ? "#6b7280" : "#257de0",
          }}
        >
          <Popup>
            <strong>#{r.id} {r.category.name}</strong><br />
            {labels[r.status]}{r.is_demo && " · DEMO"}<br />
            <Link to={`/reports/${r.id}`}>Open report</Link>
          </Popup>
        </CircleMarker>
      ))}
    </MapContainer>
  );
}

function ClickTarget({ onPick }: { onPick: (p: Point) => void }) {
  useMapEvents({ click: (e) => onPick([e.latlng.wrap().lat, e.latlng.wrap().lng]) });
  return null;
}

export function LocationPicker({ value, onPick }: { value: Point | null; onPick: (p: Point) => void }) {
  return (
    <MapContainer center={value ?? INDIA} zoom={value ? 16 : 4} className="map">
      <Tiles />
      <ClickTarget onPick={onPick} />
      {value && <Fit points={[value]} />}
      {value && <CircleMarker center={value} radius={9} pathOptions={{ color: "#fff", weight: 2, fillColor: "#257de0", fillOpacity: 1 }} />}
    </MapContainer>
  );
}
