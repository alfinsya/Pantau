import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { api, ApiError } from "./api";
type Point = {
  latitude: number;
  longitude: number;
  total: number;
  positive: number;
  negative: number;
  neutral: number;
  unknown: number;
};
type Geography = {
  revision_id: string;
  is_synthetic: boolean;
  total: number;
  located: number;
  unlocated: number;
  points: Point[];
  regions: ({ name: string } & Omit<Point, "latitude" | "longitude">)[];
  points_truncated: boolean;
};
export function DatasetGeography({
  base,
  revision,
  mode = "marker_map",
  filters = {},
  dateFrom = "",
  dateTo = "",
}: {
  base: string;
  revision: string;
  mode?: string;
  filters?: Record<string, string>;
  dateFrom?: string;
  dateTo?: string;
}) {
  const filtersKey = JSON.stringify(filters);
  const container = useRef<HTMLDivElement>(null),
    [data, D] = useState<Geography | null>(null),
    [error, E] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    D(null);
    E("");
    const params = new URLSearchParams({
      revision_id: revision,
      filters: filtersKey,
    });
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);
    api<Geography>(base + "/geography?" + params, {
      signal: abort.signal,
    })
      .then((value) => { if (!abort.signal.aborted) D(value); })
      .catch((e) => {
        if (!abort.signal.aborted)
          E(e instanceof ApiError ? e.message : "Peta gagal dimuat.");
      });
    return () => abort.abort();
  }, [base, revision, filtersKey, dateFrom, dateTo]);
  useEffect(() => {
    if (
      !container.current ||
      !data ||
      (mode === "choropleth" ? !data.regions.length : !data.points.length)
    )
      return;
    const map = L.map(container.current).setView([-2, 118], 4),
      abort = new AbortController();
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 18,
    }).addTo(map);
    const bounds: L.LatLngTuple[] = [];
    if (mode === "choropleth") {
      const normalize = (s: string) =>
        s
          .toLocaleLowerCase("id-ID")
          .replace(/^provinsi\s+/, "")
          .trim();
      fetch("/indonesia-provinces.geojson", { signal: abort.signal })
        .then((r) => {
          if (!r.ok) throw Error();
          return r.json();
        })
        .then((geo) => {
          if (abort.signal.aborted) return;
          const layer = L.geoJSON(geo, {
            style: (feature) => {
              const r = data.regions.find(
                (r) =>
                  normalize(r.name) ===
                  normalize(String(feature?.properties?.name ?? "")),
              );
              return {
                color: "#5a7566",
                weight: 1,
                fillOpacity: r ? 0.8 : 0.15,
                fillColor: !r
                  ? "#b7c4bc"
                  : r.positive > r.negative
                    ? "#159f77"
                    : r.negative > r.positive
                      ? "#e35e68"
                      : "#7185a5",
              };
            },
            onEachFeature: (feature, layer) => {
              const name = String(feature.properties?.name ?? ""),
                r = data.regions.find(
                  (r) => normalize(r.name) === normalize(name),
                ),
                content = document.createElement("div");
              content.textContent = r
                ? `${name}: ${r.total} record, positif ${r.positive}, negatif ${r.negative}, netral ${r.neutral}, unknown ${r.unknown}`
                : `${name}: tidak ada record wilayah yang cocok`;
              layer.bindPopup(content);
            },
          }).addTo(map);
          map.fitBounds(layer.getBounds());
        })
        .catch(() => {
          if (!abort.signal.aborted) E("Boundary Indonesia gagal dimuat.");
        });
    } else if (mode === "geographic_heatmap") {
      const cells = new globalThis.Map<
        string,
        { lat: number; lon: number; total: number }
      >();
      data.points.forEach((p) => {
        const lat = Math.floor(p.latitude * 10) / 10,
          lon = Math.floor(p.longitude * 10) / 10,
          key = `${lat},${lon}`,
          cell = cells.get(key) ?? { lat, lon, total: 0 };
        cell.total += p.total;
        cells.set(key, cell);
        bounds.push([p.latitude, p.longitude]);
      });
      const max = Math.max(...[...cells.values()].map((c) => c.total), 1);
      cells.forEach((c) => {
        L.rectangle(
          [
            [c.lat, c.lon],
            [c.lat + 0.1, c.lon + 0.1],
          ],
          {
            stroke: false,
            fillColor: "#e45c3b",
            fillOpacity: 0.1 + (0.8 * c.total) / max,
          },
        )
          .bindPopup(`${c.total} record dalam grid 0,1 derajat`)
          .addTo(map);
      });
    } else
      data.points.forEach((p) => {
        bounds.push([p.latitude, p.longitude]);
        const color =
          p.positive > p.negative
            ? "#159f77"
            : p.negative > p.positive
              ? "#e35e68"
              : "#7185a5";
        const content = document.createElement("div");
        content.textContent = `${p.total} record · Positif ${p.positive} · Negatif ${p.negative} · Netral ${p.neutral} · Unknown ${p.unknown}`;
        L.circleMarker([p.latitude, p.longitude], {
          radius: Math.min(28, 4 + Math.sqrt(p.total)),
          color,
          fillOpacity: 0.6,
        })
          .bindPopup(content)
          .addTo(map);
      });
    if (bounds.length)
      map.fitBounds(bounds, { padding: [30, 30], maxZoom: 10 });
    const resize = new ResizeObserver(() => map.invalidateSize());
    resize.observe(container.current);
    return () => {
      abort.abort();
      resize.disconnect();
      map.remove();
    };
  }, [data, mode]);
  return (
    <section className="v2-card">
      <h2>Geographic Sentiment Distribution</h2>
      <p>
        Koordinat berasal dari dataset, diagregasi pada presisi 0,001 derajat.
        Tidak melakukan geocoding atau menebak lokasi. Peta dasar memerlukan
        koneksi OpenStreetMap. Choropleth mencocokkan nama provinsi persis
        (tanpa awalan Provinsi, abaikan kapital); wilayah tanpa kecocokan tidak
        dianggap nol. Hijau: positif lebih banyak, merah: negatif lebih banyak,
        biru: berimbang. Heatmap menggunakan jumlah record dalam grid 0,1
        derajat.
      </p>
      {error && <p role="alert">{error}</p>}
      {data ? (
        <>
          <p>
            {data.is_synthetic ? "DATA SINTETIS · " : ""}
            {data.located} dari {data.total} record memiliki koordinat valid;{" "}
            {data.unlocated} tanpa lokasi.
          </p>
          {data.points.length ||
          (mode === "choropleth" && data.regions.length) ? (
            <div
              ref={container}
              aria-label="Peta geografis dataset"
              style={{ height: 440, width: "100%", zIndex: 0 }}
            />
          ) : (
            <p>Tidak ada lokasi valid yang sesuai visualisasi ini.</p>
          )}
          {data.points_truncated && (
            <p>Tampilan dibatasi 5.000 titik agregat.</p>
          )}
          <div className="v2-table">
            <table>
              <thead>
                <tr>
                  <th>Wilayah</th>
                  <th>Total</th>
                  <th>Positif</th>
                  <th>Negatif</th>
                  <th>Netral</th>
                  <th>Unknown</th>
                </tr>
              </thead>
              <tbody>
                {data.regions.map((r) => (
                  <tr key={r.name}>
                    <td>{r.name}</td>
                    <td>{r.total}</td>
                    <td>{r.positive}</td>
                    <td>{r.negative}</td>
                    <td>{r.neutral}</td>
                    <td>{r.unknown}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        !error && <p role="status">Menghitung distribusi geografis...</p>
      )}
    </section>
  );
}
