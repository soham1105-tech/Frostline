import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import { CloudRain, LocateFixed, Layers } from "lucide-react";
import type {
  BlockedRoadDetectionItem,
  CommunityReportItem,
  DistrictNetworkGeoJson,
  IsolationItem,
  SettlementGeospatialRiskItem,
  WeatherLatestItem,
} from "@/lib/api";

type BasemapId = "topo" | "satellite" | "contours" | "street";

const BASEMAP_CONFIG: Record<
  BasemapId,
  { label: string; url: string; attribution: string; maxZoom: number }
> = {
  topo: {
    label: "Terrain",
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
    attribution: "Tiles &copy; Esri, Garmin, USGS, NPS &copy; OpenStreetMap contributors",
    maxZoom: 17,
  },
  satellite: {
    label: "Satellite",
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attribution: "Imagery &copy; Esri, Maxar, Earthstar Geographics",
    maxZoom: 17,
  },
  contours: {
    label: "Hills",
    url: "https://tile.opentopomap.org/{z}/{x}/{y}.png",
    attribution: "&copy; OpenStreetMap contributors, SRTM | Map style &copy; OpenTopoMap (CC-BY-SA)",
    maxZoom: 16,
  },
  street: {
    label: "Roads",
    url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution: "&copy; OpenStreetMap contributors",
    maxZoom: 19,
  },
};

interface HimalayanMapProps {
  geojson: DistrictNetworkGeoJson | null;
  isolation: IsolationItem[];
  reports: CommunityReportItem[];
  weather?: WeatherLatestItem[];
  riskZones?: SettlementGeospatialRiskItem[];
  blockedRoads?: BlockedRoadDetectionItem[];
  highlightedRouteSegments?: { primary: string[]; alternative: string[] } | null;
  showRiskHalos?: boolean;
  selectedSettlementCode?: string | null;
  onSelectSettlement?: (code: string) => void;
  liveTick?: number;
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

function friendlyCorridorLabel(status?: string): string {
  switch (status) {
    case "closed":
      return "Closed";
    case "restricted":
      return "Caution";
    case "open":
      return "Open";
    default:
      return "Checking";
  }
}

// Smart label placement so neighboring Himalayan valley markers never overlap at default zoom
const SETTLEMENT_LABEL_ANCHOR: Record<string, "top" | "bottom" | "left" | "right"> = {
  "LS-DARCHA": "top",
  "LS-JISPA": "right",
  "LS-KEYLONG": "left",
  "LS-SISSU": "bottom",
  "LS-UDAIPUR": "bottom",
  "LS-LOSAR": "top",
  "LS-KIBBER": "top",
  "LS-KAZA": "bottom",
  "LS-TABO": "bottom",
};

function settlementMarkerIcon(
  code: string,
  name: string,
  score: number | null,
  band: string | undefined,
  tempC: number | null,
  selected: boolean
): L.DivIcon {
  const bg = riskFill(band);
  const ring = selected ? "box-shadow:0 0 0 3px #0D0F0E;" : "box-shadow:0 2px 5px rgba(20,23,21,0.22);";
  const badgeText =
    score !== null
      ? String(Math.round(score))
      : tempC !== null
        ? `${Math.round(tempC)}°`
        : "●";
  const labelStyle = selected
    ? "background:#0D0F0E;color:#FFFFFF;border:1px solid #0D0F0E;"
    : "background:rgba(255,255,255,0.96);color:#141715;border:1px solid #D6D3C9;box-shadow:0 1px 2px rgba(20,23,21,0.12);";
  const safeName = escapeHtml(name);
  const anchor = SETTLEMENT_LABEL_ANCHOR[code] ?? "bottom";
  const labelPos =
    anchor === "top"
      ? "left:50%;bottom:28px;transform:translateX(-50%);"
      : anchor === "left"
        ? "right:28px;top:50%;transform:translateY(-50%);"
        : anchor === "right"
          ? "left:28px;top:50%;transform:translateY(-50%);"
          : "left:50%;top:28px;transform:translateX(-50%);";
  return L.divIcon({
    className: "frostline-map-marker",
    iconSize: [24, 24],
    iconAnchor: [12, 12],
    html: `<div style="position:relative;width:24px;height:24px;">
      <div style="width:24px;height:24px;border-radius:999px;background:${bg};color:#FFFFFF;border:2px solid #FFFFFF;display:flex;align-items:center;justify-content:center;font-family:'JetBrains Mono',monospace;font-size:9.5px;font-weight:700;${ring}">${escapeHtml(badgeText)}</div>
      <span style="position:absolute;${labelPos}padding:0px 5px;border-radius:4px;${labelStyle}font-size:9.5px;font-weight:600;line-height:15px;white-space:nowrap;pointer-events:none;">${safeName}</span>
    </div>`,
  });
}

function passMarkerIcon(name: string, elevation: number, status: string, isTunnel: boolean): L.DivIcon {
  const stroke = corridorStroke(status);
  const symbol = isTunnel ? "T" : "▲";
  const safeTitle = escapeHtml(`${name} (${elevation}m) — ${friendlyCorridorLabel(status)}`);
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
  weather = [],
  riskZones = [],
  blockedRoads = [],
  highlightedRouteSegments = null,
  showRiskHalos = true,
  selectedSettlementCode,
  onSelectSettlement,
  liveTick = 0,
  heightClass = "h-[360px] sm:h-[480px] lg:h-[540px]",
}: HimalayanMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const baseLayerRef = useRef<L.TileLayer | null>(null);
  const radarLayerRef = useRef<L.TileLayer | null>(null);
  const userLocationLayerRef = useRef<L.LayerGroup | null>(null);
  const layerGroupRef = useRef<L.LayerGroup | null>(null);
  const boundsRef = useRef<L.LatLngBounds | null>(null);
  const hasFittedRef = useRef(false);

  const [basemap, setBasemap] = useState<BasemapId>("topo");
  const [radarEnabled, setRadarEnabled] = useState(false);
  const [radarNote, setRadarNote] = useState<string | null>(null);
  const [gpsStatus, setGpsStatus] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string>(() =>
    new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })
  );

  // Track real-time refresh timestamp whenever live SSE updates arrive
  useEffect(() => {
    if (liveTick > 0 || geojson || reports.length > 0) {
      setLastUpdated(
        new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })
      );
    }
  }, [liveTick, geojson, reports]);

  // Initialise Leaflet map once with free, zero-API-key Esri World Topographic tiles
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, {
      center: [32.46, 77.42],
      zoom: 9,
      zoomControl: true,
    });

    const initialCfg = BASEMAP_CONFIG.topo;
    const initialTile = L.tileLayer(initialCfg.url, {
      attribution: initialCfg.attribution,
      maxZoom: initialCfg.maxZoom,
    }).addTo(map);
    baseLayerRef.current = initialTile;

    layerGroupRef.current = L.layerGroup().addTo(map);
    userLocationLayerRef.current = L.layerGroup().addTo(map);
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
      baseLayerRef.current = null;
      radarLayerRef.current = null;
      userLocationLayerRef.current = null;
      layerGroupRef.current = null;
    };
  }, []);

  // Switch free basemap cleanly without recreating the map
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const cfg = BASEMAP_CONFIG[basemap];
    if (baseLayerRef.current) {
      map.removeLayer(baseLayerRef.current);
    }
    baseLayerRef.current = L.tileLayer(cfg.url, {
      attribution: cfg.attribution,
      maxZoom: cfg.maxZoom,
    }).addTo(map);
    baseLayerRef.current.bringToBack();
  }, [basemap]);

  // Optional 100% free RainViewer real-time precipitation radar overlay (no API key required)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (!radarEnabled) {
      if (radarLayerRef.current) {
        map.removeLayer(radarLayerRef.current);
        radarLayerRef.current = null;
      }
      setRadarNote(null);
      return;
    }

    let cancelled = false;
    setRadarNote("Loading rain & snow...");
    fetch("https://api.rainviewer.com/public/weather-maps.json")
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<{
          host?: string;
          radar?: { past?: Array<{ time: number; path: string }> };
        }>;
      })
      .then((data) => {
        if (cancelled || !mapRef.current) return;
        const past = data.radar?.past ?? [];
        const latest = past[past.length - 1];
        const host = data.host ?? "https://tilecache.rainviewer.com";
        if (!latest?.path) {
          setRadarNote("Rain & snow map temporarily unavailable");
          return;
        }
        if (radarLayerRef.current) {
          mapRef.current.removeLayer(radarLayerRef.current);
        }
        radarLayerRef.current = L.tileLayer(
          `${host}${latest.path}/256/{z}/{x}/{y}/2/1_1.png`,
          {
            opacity: 0.55,
            maxZoom: 12,
            attribution: "Rain & Snow &copy; RainViewer",
          }
        ).addTo(mapRef.current);
        const radarTime = new Date(latest.time * 1000).toLocaleTimeString([], {
          hour: "2-digit",
          minute: "2-digit",
        });
        setRadarNote(`Rain & snow · ${radarTime}`);
      })
      .catch(() => {
        if (!cancelled) {
          setRadarNote("Needs internet for rain & snow layer");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [radarEnabled]);

  function handleLocateMe() {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setGpsStatus("Location is not available on this device");
      return;
    }
    setGpsStatus("Finding your location...");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const map = mapRef.current;
        const locGroup = userLocationLayerRef.current;
        if (!map || !locGroup) return;
        const { latitude, longitude, accuracy } = pos.coords;
        locGroup.clearLayers();
        L.circle([latitude, longitude], {
          radius: Math.max(accuracy, 30),
          color: "#1D4ED8",
          weight: 1.5,
          fillColor: "#3B82F6",
          fillOpacity: 0.16,
        }).addTo(locGroup);
        L.circleMarker([latitude, longitude], {
          radius: 7,
          color: "#FFFFFF",
          weight: 2.5,
          fillColor: "#1D4ED8",
          fillOpacity: 1,
        })
          .bindPopup(
            `<strong>Your Location</strong><br/>Within ${Math.round(accuracy)} m`
          )
          .addTo(locGroup)
          .openPopup();
        map.setView([latitude, longitude], Math.max(map.getZoom(), 11));
        setGpsStatus(`Within ${Math.round(accuracy)}m`);
      },
      () => {
        setGpsStatus("Location permission denied");
      },
      { enableHighAccuracy: true, timeout: 10_000 }
    );
  }

  useEffect(() => {
    const group = layerGroupRef.current;
    const map = mapRef.current;
    if (!group || !map) return;
    group.clearLayers();

    const isoByCode = new Map(isolation.map((i) => [i.settlement_code, i]));
    const wxByCode = new Map(weather.map((w) => [w.settlement_code, w]));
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
            `<strong>${escapeHtml(zone.settlement_name)} Risk Area</strong><br/>` +
              `Risk score: <b>${escapeHtml(zone.composite_geospatial_risk_score)}/100 (${escapeHtml(zone.risk_band)})</b><br/>` +
              `Evacuation route: <b>${escapeHtml(zone.evacuation_feasibility.replaceAll("_", " "))}</b><br/>` +
              `People recorded: ${zone.exposed_population !== null ? escapeHtml(zone.exposed_population) : "Not entered yet"}`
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
                `Road status: <b>${escapeHtml(friendlyCorridorLabel(opStatus))}</b>` +
                (isSuspectedBlocked
                  ? `<br/><span style="color:#B45309;font-weight:600;">Reported blocked (waiting for officer check)</span>`
                  : "") +
                (isPrimaryRoute
                  ? `<br/><span style="color:#0D0F0E;font-weight:600;">Primary safe evacuation route</span>`
                  : isAltRoute
                    ? `<br/><span style="color:#1D4ED8;font-weight:600;">Alternative safe detour</span>`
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
                `${escapeHtml(feat.properties.highway_ref)} · Status: <b>${escapeHtml(friendlyCorridorLabel(opStatus))}</b>`
            )
            .addTo(group);
        } else if (layer === "settlement" && feat.geometry.type === "Point") {
          const [lon, lat] = feat.geometry.coordinates as number[];
          boundsPoints.push([lat, lon]);
          const code = String(feat.properties.code);
          const name = String(feat.properties.name);
          const iso = isoByCode.get(code);
          const wx = wxByCode.get(code)?.latest_snapshot ?? null;
          const isSelected = selectedSettlementCode === code;
          const weatherHtml = wx
            ? `<br/>Live weather: <b>${wx.temperature_c.toFixed(1)}°C</b> · Snow ${wx.snowfall_cm.toFixed(1)} cm · Wind ${Math.round(wx.wind_speed_kmh)} km/h`
            : "";
          const marker = L.marker([lat, lon], {
            icon: settlementMarkerIcon(
              code,
              name,
              iso ? iso.risk_score : null,
              iso?.risk_band,
              wx ? wx.temperature_c : null,
              isSelected
            ),
            zIndexOffset: isSelected ? 500 : 200,
          }).bindPopup(
            `<strong>${escapeHtml(name)}</strong> · ${escapeHtml(feat.properties.elevation_m)} m<br/>` +
              `${escapeHtml(feat.properties.valley)} Valley` +
              (iso
                ? `<br/>Cut-off risk: <b>${escapeHtml(Math.round(iso.risk_score))}/100 (${escapeHtml(iso.risk_band)})</b>`
                : "") +
              weatherHtml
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
          `<strong>${escapeHtml(rep.title)}</strong><br/>${escapeHtml(rep.category.replaceAll("_", " "))}<br/>Status: <b>${escapeHtml(rep.verification_status === "responder_verified" ? "Confirmed by Officer" : "Waiting for Officer Check")}</b>`
        )
        .addTo(group);
    }
  }, [
    geojson,
    isolation,
    weather,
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
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-canvas-border bg-canvas-rail/70 px-3.5 py-2.5 sm:px-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-emerald-600" aria-hidden="true" />
          <span className="text-xs font-semibold text-ink-primary">
            Live Lahaul-Spiti Road &amp; Village Map
          </span>
          <span className="font-mono text-[11px] text-ink-muted">· {lastUpdated}</span>
        </div>

        {/* 1-Click Free Real Basemap Switcher + Live Radar + Real GPS */}
        <div className="flex flex-wrap items-center gap-1.5">
          <div
            role="group"
            aria-label="Map style"
            className="inline-flex items-center rounded-lg border border-canvas-border bg-white p-0.5"
          >
            <Layers className="mx-1.5 h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
            {(Object.keys(BASEMAP_CONFIG) as BasemapId[]).map((id) => (
              <button
                key={id}
                type="button"
                onClick={() => setBasemap(id)}
                className={`min-h-[30px] rounded-md px-2 text-[11px] font-semibold transition-colors ${
                  basemap === id
                    ? "bg-[#0D0F0E] text-white"
                    : "text-ink-secondary hover:bg-canvas-ground hover:text-ink-primary"
                }`}
              >
                {BASEMAP_CONFIG[id].label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setRadarEnabled((v) => !v)}
            className={`inline-flex min-h-[32px] items-center gap-1 rounded-lg border px-2.5 text-[11px] font-semibold transition-colors ${
              radarEnabled
                ? "border-sky-600 bg-sky-50 text-sky-900"
                : "border-canvas-border bg-white text-ink-secondary hover:bg-canvas-ground hover:text-ink-primary"
            }`}
          >
            <CloudRain className="h-3.5 w-3.5" />
            Rain &amp; Snow
          </button>

          <button
            type="button"
            onClick={handleLocateMe}
            className="inline-flex min-h-[32px] items-center gap-1 rounded-lg border border-canvas-border bg-white px-2.5 text-[11px] font-semibold text-ink-secondary hover:bg-canvas-ground hover:text-ink-primary"
          >
            <LocateFixed className="h-3.5 w-3.5" />
            My Location
          </button>
        </div>
      </div>

      {/* Compact Legend & Live Overlay Status */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-canvas-border bg-white px-3.5 py-1.5 text-[11px] font-medium text-ink-secondary sm:px-4">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-[#B42318]" /> Closed / High Risk
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-[#C2410C]" /> Caution / At Risk
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-[#166534]" /> Open Road
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rotate-45 border border-sepal bg-white" /> Pass
          </span>
          {highlightedRouteSegments && highlightedRouteSegments.primary.length > 0 && (
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-1 w-4 rounded bg-[#0D0F0E]" /> Safe Route
            </span>
          )}
        </div>
        {(radarNote || gpsStatus) && (
          <div className="flex items-center gap-2 font-mono text-[10.5px] text-sepal-ink">
            {radarNote && <span>{radarNote}</span>}
            {gpsStatus && <span>{gpsStatus}</span>}
          </div>
        )}
      </div>

      <div
        ref={containerRef}
        aria-label="Lahaul-Spiti interactive geospatial map"
        className={`w-full ${heightClass}`}
      />
    </div>
  );
}
