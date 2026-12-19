import { useEffect, useRef } from "react";
import L from "leaflet";
import type {
  BlockedRoadDetectionItem,
  CommunityReportItem,
  DistrictNetworkGeoJson,
  IsolationItem,
  SettlementGeospatialRiskItem,
} from "@/lib/api";

interface HimalayanMapProps {
  geojson: DistrictNetworkGeoJson | null;
  isolation: IsolationItem[];
  reports: CommunityReportItem[];
  riskZones?: SettlementGeospatialRiskItem[];
  blockedRoads?: BlockedRoadDetectionItem[];
  highlightedRouteSegments?: { primary: string[]; alternative: string[] } | null;
  showRiskHalos?: boolean;
  selectedSettlementCode?: string | null;
  onSelectSettlement?: (code: string) => void;
  heightClass?: string;
}

function escapeHtml(raw: unknown): string {
  return String(raw ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function riskFill(band?: string): string {
  switch (band) {
    case "critical":
      return "#B42318";
    case "high":
      return "#C2410C";
    case "moderate":
      return "#A16207";
    default:
      return "#404334";
  }
}

function corridorStroke(status?: string): string {
  switch (status) {
    case "closed":
      return "#B42318";
    case "restricted":
      return "#C2410C";
    case "open":
      return "#166534";
    default:
      return "#757A66";
  }
}

function settlementMarkerIcon(name: string, score: number | null, band: string | undefined, selected: boolean): L.DivIcon {
  const bg = riskFill(band);
  const ring = selected ? "box-shadow:0 0 0 3px #0D0F0E;" : "box-shadow:0 2px 5px rgba(20,23,21,0.22);";
  const label = score !== null ? Math.round(score) : "–";
  const labelStyle = selected
    ? "background:#0D0F0E;color:#FFFFFF;border:1px solid #0D0F0E;"
    : "background:rgba(255,255,255,0.94);color:#141715;border:1px solid #E2E0D8;";
  const safeName = escapeHtml(name);
  return L.divIcon({
    className: "frostline-map-marker",
    iconSize: [28, 28],
    iconAnchor: [14, 14],
    html: `<div style="display:flex;flex-direction:column;align-items:center;">
      <div style="width:24px;height:24px;border-radius:999px;background:${bg};color:#FFFFFF;border:2px solid #FFFFFF;display:flex;align-items:center;justify-content:center;font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:700;${ring}">${label}</div>
      <span style="margin-top:2px;padding:0px 5px;border-radius:4px;${labelStyle}font-size:9.5px;font-weight:600;line-height:15px;white-space:nowrap;">${safeName}</span>
    </div>`,
  });
}

function passMarkerIcon(name: string, elevation: number, status: string, isTunnel: boolean): L.DivIcon {
  const stroke = corridorStroke(status);
  const symbol = isTunnel ? "T" : "▲";
  const safeTitle = escapeHtml(`${name} (${elevation}m) — ${status}`);
  return L.divIcon({
    className: "frostline-map-marker",
    iconSize: [24, 24],
    iconAnchor: [12, 12],
    html: `<div title="${safeTitle}" style="width:22px;height:22px;transform:rotate(45deg);background:#FFFFFF;border:2.5px solid ${stroke};border-radius:4px;display:flex;align-items:center;justify-content:center;box-shadow:0 1px 4px rgba(20,23,21,0.18);">
      <span style="transform:rotate(-45deg);font-size:9px;font-weight:700;color:${stroke};">${symbol}</span>
    </div>`,
  });
}

function reportMarkerIcon(verified: boolean): L.DivIcon {
  const color = verified ? "#166534" : "#B45309";
  return L.divIcon({
    className: "frostline-map-marker",
    iconSize: [18, 18],
    iconAnchor: [9, 9],
    html: `<div style="width:14px;height:14px;border-radius:4px;background:${color};border:2px solid #FFFFFF;box-shadow:0 1px 4px rgba(20,23,21,0.25);"></div>`,
  });
}

export function HimalayanMap({
  geojson,
  isolation,
  reports,
  riskZones = [],
  blockedRoads = [],
  highlightedRouteSegments = null,
  showRiskHalos = true,
  selectedSettlementCode,
  onSelectSettlement,
  heightClass = "h-[360px] sm:h-[480px] lg:h-[540px]",
}: HimalayanMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerGroupRef = useRef<L.LayerGroup | null>(null);
  const boundsRef = useRef<L.LatLngBounds | null>(null);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, {
      center: [32.46, 77.42],
      zoom: 9,
      zoomControl: true,
    });

    // Sunlight-readable, no-API-key-required Himalayan topographic & street basemaps
    const topoLayer = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
      {
        attribution: "Tiles &copy; Esri, Garmin, USGS, NPS &copy; OpenStreetMap contributors",
        maxZoom: 17,
      }
    );
    const osmLayer = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
      maxZoom: 19,
    });

    const baseLayers: Record<string, L.TileLayer> = {
      "Topographic": topoLayer,
      "OpenStreetMap": osmLayer,
    };

    const cartoKey = import.meta.env.VITE_CARTO_API_KEY as string | undefined;
    if (cartoKey) {
      baseLayers["CARTO Voyager"] = L.tileLayer(
        `https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png?api_key=${encodeURIComponent(cartoKey)}`,
        {
          attribution: "&copy; OpenStreetMap &copy; CARTO",
          maxZoom: 18,
        }
      );
    }

    topoLayer.addTo(map);
    L.control.layers(baseLayers, undefined, { position: "topright", collapsed: true }).addTo(map);

    layerGroupRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;

    const ro =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => {
            map.invalidateSize();
            if (boundsRef.current) {
              map.fitBounds(boundsRef.current, { padding: [36, 36], maxZoom: 9.5 });
            }
          })
        : null;
    if (ro && containerRef.current) ro.observe(containerRef.current);

    return () => {
      ro?.disconnect();
      map.remove();
      mapRef.current = null;
      layerGroupRef.current = null;
    };
  }, []);

  const hasFittedRef = useRef(false);

  useEffect(() => {
    const group = layerGroupRef.current;
    const map = mapRef.current;
    if (!group || !map) return;
    group.clearLayers();

    const isoByCode = new Map(isolation.map((i) => [i.settlement_code, i]));
    const suspectedBlockSet = new Set(
      blockedRoads
        .filter((b) => b.detection_state === "suspected_blocked_unverified")
        .map((b) => b.segment_code)
    );
    const primarySegSet = new Set(highlightedRouteSegments?.primary ?? []);
    const altSegSet = new Set(highlightedRouteSegments?.alternative ?? []);
    const boundsPoints: [number, number][] = [];

    if (showRiskHalos && riskZones.length > 0) {
      for (const zone of riskZones) {
        const fill = riskFill(zone.risk_band);
        L.circle([zone.latitude, zone.longitude], {
          radius: zone.risk_radius_m,
          color: fill,
          weight: 1.2,
          opacity: 0.45,
          fillColor: fill,
          fillOpacity: zone.risk_band === "critical" ? 0.16 : zone.risk_band === "high" ? 0.12 : 0.07,
          interactive: true,
        })
          .bindPopup(
            `<strong>${escapeHtml(zone.settlement_name)} Risk Zone</strong><br/>` +
              `Composite Geospatial Risk: <b>${escapeHtml(zone.composite_geospatial_risk_score)}/100 (${escapeHtml(zone.risk_band)})</b><br/>` +
              `Evacuation: <b>${escapeHtml(zone.evacuation_feasibility.replaceAll("_", " "))}</b><br/>` +
              `Exposed population: ${zone.exposed_population !== null ? escapeHtml(`${zone.exposed_population} (${zone.exposure_basis.replaceAll("_", " ")})`) : "Unrecorded"}`
          )
          .addTo(group);
      }
    }

    if (geojson) {
      for (const feat of geojson.features) {
        const layer = String(feat.properties.layer ?? "");
        if (layer === "road_segment" && feat.geometry.type === "LineString") {
          const coords = (feat.geometry.coordinates as number[][]).map(
            ([lon, lat]) => [lat, lon] as [number, number]
          );
          coords.forEach((pt) => boundsPoints.push(pt));
          const segCode = String(feat.properties.code ?? "");
          const opStatus = String(feat.properties.operational_status ?? "unknown");
          const isSuspectedBlocked = suspectedBlockSet.has(segCode);
          const isPrimaryRoute = primarySegSet.has(segCode);
          const isAltRoute = !isPrimaryRoute && altSegSet.has(segCode);

          L.polyline(coords, {
            color: isPrimaryRoute
              ? "#0D0F0E"
              : isAltRoute
                ? "#1D4ED8"
                : isSuspectedBlocked
                  ? "#B45309"
                  : corridorStroke(opStatus),
            weight: isPrimaryRoute ? 5.5 : isAltRoute ? 4 : opStatus === "closed" || isSuspectedBlocked ? 4.5 : 3,
            opacity: isPrimaryRoute || isAltRoute ? 0.96 : opStatus === "unknown" ? 0.72 : 0.95,
            dashArray: isAltRoute
              ? "8 6"
              : isSuspectedBlocked
                ? "4 6"
                : opStatus === "unknown"
                  ? "6 6"
                  : undefined,
          })
            .bindPopup(
              `<strong>${escapeHtml(feat.properties.name)}</strong><br/>` +
                `${escapeHtml(feat.properties.highway_ref)} · ${escapeHtml(feat.properties.length_km)} km<br/>` +
                `Corridor status: <b>${escapeHtml(opStatus)}</b>` +
                (isSuspectedBlocked
                  ? `<br/><span style="color:#B45309;font-weight:600;">Suspected blockage reported (unverified)</span>`
                  : "") +
                (isPrimaryRoute
                  ? `<br/><span style="color:#0D0F0E;font-weight:600;">Active primary evacuation corridor</span>`
                  : isAltRoute
                    ? `<br/><span style="color:#1D4ED8;font-weight:600;">Alternative evacuation detour</span>`
                    : "")
            )
            .addTo(group);
        } else if (layer === "mountain_pass" && feat.geometry.type === "Point") {
          const [lon, lat] = feat.geometry.coordinates as number[];
          boundsPoints.push([lat, lon]);
          const opStatus = String(feat.properties.operational_status ?? "unknown");
          const isTunnel = Boolean(feat.properties.is_tunnel);
          L.marker([lat, lon], {
            icon: passMarkerIcon(
              String(feat.properties.name),
              Number(feat.properties.elevation_m),
              opStatus,
              isTunnel
            ),
            zIndexOffset: 100,
          })
            .bindPopup(
              `<strong>${escapeHtml(feat.properties.name)}</strong> (${escapeHtml(feat.properties.elevation_m)} m)<br/>` +
                `${escapeHtml(feat.properties.highway_ref)} · Status: <b>${escapeHtml(opStatus)}</b>`
            )
            .addTo(group);
        } else if (layer === "settlement" && feat.geometry.type === "Point") {
          const [lon, lat] = feat.geometry.coordinates as number[];
          boundsPoints.push([lat, lon]);
          const code = String(feat.properties.code);
          const name = String(feat.properties.name);
          const iso = isoByCode.get(code);
          const isSelected = selectedSettlementCode === code;
          const marker = L.marker([lat, lon], {
            icon: settlementMarkerIcon(
              name,
              iso ? iso.risk_score : null,
              iso?.risk_band,
              isSelected
            ),
            zIndexOffset: isSelected ? 500 : 200,
          }).bindPopup(
            `<strong>${escapeHtml(name)}</strong> · ${escapeHtml(feat.properties.elevation_m)} m<br/>` +
              `${escapeHtml(feat.properties.valley)} Valley<br/>` +
              (iso
                ? `Isolation Risk: <b>${escapeHtml(iso.risk_score)}/100 (${escapeHtml(iso.risk_band)})</b><br/>Confidence: ${Math.round(iso.confidence * 100)}%`
                : "Evaluation pending")
          );
          if (onSelectSettlement) {
            marker.on("click", () => onSelectSettlement(code));
          }
          marker.addTo(group);
        }
      }
    }

    if (boundsPoints.length > 1) {
      const nextBounds = L.latLngBounds(boundsPoints);
      boundsRef.current = nextBounds;
      if (!hasFittedRef.current) {
        map.fitBounds(nextBounds, {
          padding: [40, 40],
          maxZoom: 9.5,
        });
        hasFittedRef.current = true;
      }
    }

    for (const rep of reports) {
      L.marker([rep.latitude, rep.longitude], {
        icon: reportMarkerIcon(rep.verification_status === "responder_verified"),
      })
        .bindPopup(
          `<strong>${escapeHtml(rep.title)}</strong><br/>${escapeHtml(rep.category.replace("_", " "))}<br/>Status: <b>${escapeHtml(rep.verification_status)}</b>`
        )
        .addTo(group);
    }
  }, [
    geojson,
    isolation,
    reports,
    riskZones,
    blockedRoads,
    highlightedRouteSegments,
    showRiskHalos,
    selectedSettlementCode,
    onSelectSettlement,
  ]);

  return (
    <div className="overflow-hidden rounded-2xl border border-canvas-border bg-white shadow-instrument">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-canvas-border bg-canvas-rail/70 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <span className="h-2.5 w-2.5 rounded-full bg-sepal" aria-hidden="true" />
          <span className="text-xs font-semibold text-ink-primary">
            Lahaul-Spiti Topographic Corridor Map
          </span>
          <span className="hidden font-mono text-[11px] text-ink-muted sm:inline">
            32.09°–32.91°N · 2,740–5,091m
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[11px] font-medium text-ink-secondary">
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-[#B42318]" /> Critical / Closed
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-[#C2410C]" /> High / Restricted
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-[#404334]" /> Low Risk
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rotate-45 border border-sepal bg-white" /> Pass
          </span>
          {highlightedRouteSegments && highlightedRouteSegments.primary.length > 0 && (
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-1 w-4 rounded bg-[#0D0F0E]" /> Evac Route
            </span>
          )}
        </div>
      </div>
      <div
        ref={containerRef}
        aria-label="Lahaul-Spiti interactive geospatial map"
        className={`w-full ${heightClass}`}
      />
    </div>
  );
}
