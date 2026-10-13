import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";
import { formatDistance } from "../api";
import type { Clinic } from "../types";

/** Leaflet map. Uses circle markers so no marker image files need bundling. Loaded lazily, only when results exist. */
export default function ClinicMap({ origin, clinics, label, youLabel }: {
  origin: { lat: number; lng: number }; clinics: Clinic[]; label: string; youLabel: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!box.current) return;
    const map = L.map(box.current, { scrollWheelZoom: false });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    const popup = (text: string) => { const el = document.createElement("span"); el.textContent = text; return el; };   // textContent: no HTML injection
    const points: L.LatLngExpression[] = [[origin.lat, origin.lng]];
    L.circleMarker([origin.lat, origin.lng], { radius: 9, color: "#1d4ed8", fillColor: "#3b82f6", fillOpacity: 1, weight: 3 })
      .bindPopup(popup(youLabel)).addTo(map);
    for (const c of clinics) {
      points.push([c.lat, c.lng]);
      L.circleMarker([c.lat, c.lng], { radius: 8, color: "#7f1d1d", fillColor: "#dc2626", fillOpacity: 0.95, weight: 2 })
        .bindPopup(popup(`${c.name} (${formatDistance(c.distance_m)})`)).addTo(map);
    }
    map.fitBounds(L.latLngBounds(points), { padding: [28, 28], maxZoom: 16 });
    return () => { map.remove(); };
  }, [origin, clinics, youLabel]);
  return <div ref={box} role="region" aria-label={label} className="h-72 w-full overflow-hidden rounded-xl border border-slate-300" />;
}
