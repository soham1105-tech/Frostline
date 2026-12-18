import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { CloudSnow, Compass, Eye, Layers, Mountain, RotateCcw } from "lucide-react";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import {
  fetchDistrictDemGrid,
  type DemGridResponse,
  type DistrictNetworkGeoJson,
  type IsolationItem,
  type MountainPassItem,
  type SimulationRunItem,
  type WeatherLatestItem,
} from "@/lib/api";
import {
  BOARD_DEPTH,
  BOARD_WIDTH,
  computeTerrainPixelRgb,
  elevationToWorldY,
  latLonToWorld3D,
  sampleDemElevation,
} from "@/lib/terrainMath";

interface HimalayanTerrain3DProps {
  districtCode: string;
  geojson: DistrictNetworkGeoJson | null;
  passes: MountainPassItem[];
  weather: WeatherLatestItem[];
  isolation: IsolationItem[];
  scenarios?: SimulationRunItem[];
  activeScenarioId?: string | null;
  onSelectScenarioId?: (id: string | null) => void;
  selectedSettlementCode?: string | null;
  onSelectSettlement?: (code: string) => void;
  heightClass?: string;
}

interface CameraPreset {
  id: string;
  label: string;
  position: [number, number, number];
  target: [number, number, number];
}

const CAMERA_PRESETS: CameraPreset[] = [
  {
    id: "overview",
    label: "District Overview",
    position: [0.5, 13.8, 16.2],
    target: [0.0, 1.3, 0.2],
  },
  {
    id: "kunzum",
    label: "Kunzum Pass",
    position: [0.6, 5.8, 7.6],
    target: [0.8, 1.8, 0.9],
  },
  {
    id: "rohtang",
    label: "Rohtang & Atal",
    position: [-5.8, 5.6, 8.8],
    target: [-3.9, 1.4, 3.2],
  },
  {
    id: "spiti",
    label: "Spiti Valley",
    position: [8.8, 6.4, 9.6],
    target: [5.2, 1.8, 2.4],
  },
  {
    id: "north",
    label: "Baralacha & Shinku La",
    position: [-4.6, 6.8, 4.2],
    target: [-2.8, 2.0, -3.4],
  },
];

interface ProjectedLabel {
  id: string;
  kind: "settlement" | "pass";
  code: string;
  name: string;
  elevationM: number;
  score: number | null;
  band?: string;
  status?: string;
  isTunnel?: boolean;
  isIsolated?: boolean;
  x: number;
  y: number;
  visible: boolean;
}

function riskColorHex(band?: string, isIsolated?: boolean): number {
  if (isIsolated) return 0xb42318;
  switch (band) {
    case "critical":
      return 0xb42318;
    case "high":
      return 0xc2410c;
    case "moderate":
      return 0xa16207;
    default:
      return 0x404334;
  }
}

function corridorColorHex(status?: string): number {
  switch (status) {
    case "closed":
      return 0xb42318;
    case "restricted":
      return 0xc2410c;
    case "open":
      return 0x166534;
    default:
      return 0x6d725d;
  }
}

function buildTerrainTexture(
  dem: DemGridResponse,
  options: {
    showContours: boolean;
    showSnowline: boolean;
    freezingLevelM: number | null;
    stormSnowfallCm: number;
  }
): THREE.CanvasTexture {
  const texW = 576;
  const texH = 384;
  const canvas = document.createElement("canvas");
  canvas.width = texW;
  canvas.height = texH;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    return new THREE.CanvasTexture(canvas);
  }
  const imgData = ctx.createImageData(texW, texH);
  const data = imgData.data;

  for (let py = 0; py < texH; py++) {
    const v = py / (texH - 1);
    const lat = dem.bounds.north - v * (dem.bounds.north - dem.bounds.south);
    for (let px = 0; px < texW; px++) {
      const u = px / (texW - 1);
      const lon = dem.bounds.west + u * (dem.bounds.east - dem.bounds.west);
      const elev = sampleDemElevation(dem, lat, lon);
      const [r, g, b] = computeTerrainPixelRgb(elev, options);
      const idx = (py * texW + px) * 4;
      data[idx] = r;
      data[idx + 1] = g;
      data[idx + 2] = b;
      data[idx + 3] = 255;
    }
  }
  ctx.putImageData(imgData, 0, 0);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;
  texture.needsUpdate = true;
  return texture;
}

function buildPlinthGeometry(dem: DemGridResponse, exaggeration: number): THREE.BufferGeometry {
  const positions: number[] = [];
  const baseY = -0.58;
  const { rows, cols, elevations_m } = dem;

  const pushQuad = (
    x0: number,
    y0: number,
    z0: number,
    x1: number,
    y1: number,
    z1: number
  ) => {
    positions.push(
      x0, y0, z0, x0, baseY, z0, x1, y1, z1,
      x1, y1, z1, x0, baseY, z0, x1, baseY, z1
    );
  };

  // South edge (row = rows - 1, west -> east)
  for (let c = 0; c < cols - 1; c++) {
    const x0 = (c / (cols - 1) - 0.5) * BOARD_WIDTH;
    const x1 = ((c + 1) / (cols - 1) - 0.5) * BOARD_WIDTH;
    const z = 0.5 * BOARD_DEPTH;
    const y0 = elevationToWorldY(elevations_m[(rows - 1) * cols + c], exaggeration);
    const y1 = elevationToWorldY(elevations_m[(rows - 1) * cols + c + 1], exaggeration);
    pushQuad(x0, y0, z, x1, y1, z);
  }
  // North edge (row = 0, east -> west)
  for (let c = cols - 1; c > 0; c--) {
    const x0 = (c / (cols - 1) - 0.5) * BOARD_WIDTH;
    const x1 = ((c - 1) / (cols - 1) - 0.5) * BOARD_WIDTH;
    const z = -0.5 * BOARD_DEPTH;
    const y0 = elevationToWorldY(elevations_m[c], exaggeration);
    const y1 = elevationToWorldY(elevations_m[c - 1], exaggeration);
    pushQuad(x0, y0, z, x1, y1, z);
  }
  // West edge (col = 0, north -> south)
  for (let r = 0; r < rows - 1; r++) {
    const x = -0.5 * BOARD_WIDTH;
    const z0 = (r / (rows - 1) - 0.5) * BOARD_DEPTH;
    const z1 = ((r + 1) / (rows - 1) - 0.5) * BOARD_DEPTH;
    const y0 = elevationToWorldY(elevations_m[r * cols], exaggeration);
    const y1 = elevationToWorldY(elevations_m[(r + 1) * cols], exaggeration);
    pushQuad(x, y0, z0, x, y1, z1);
  }
  // East edge (col = cols - 1, south -> north)
  for (let r = rows - 1; r > 0; r--) {
    const x = 0.5 * BOARD_WIDTH;
    const z0 = (r / (rows - 1) - 0.5) * BOARD_DEPTH;
    const z1 = ((r - 1) / (rows - 1) - 0.5) * BOARD_DEPTH;
    const y0 = elevationToWorldY(elevations_m[r * cols + cols - 1], exaggeration);
    const y1 = elevationToWorldY(elevations_m[(r - 1) * cols + cols - 1], exaggeration);
    pushQuad(x, y0, z0, x, y1, z1);
  }

  const geom = new THREE.BufferGeometry();
  geom.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geom.computeVertexNormals();
  return geom;
}

export function HimalayanTerrain3D({
  districtCode,
  geojson,
  passes,
  weather,
  isolation,
  scenarios = [],
  activeScenarioId = null,
  onSelectScenarioId,
  selectedSettlementCode,
  onSelectSettlement,
  heightClass = "h-[460px] sm:h-[540px]",
}: HimalayanTerrain3DProps) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [dem, setDem] = useState<DemGridResponse | null>(null);
  const [demError, setDemError] = useState<string | null>(null);
  const [webglError, setWebglError] = useState<string | null>(null);

  const [exaggeration, setExaggeration] = useState<number>(2.5);
  const [showContours, setShowContours] = useState<boolean>(true);
  const [showSnowline, setShowSnowline] = useState<boolean>(true);
  const [activePreset, setActivePreset] = useState<string>("overview");
  const [labels, setLabels] = useState<ProjectedLabel[]>([]);

  // Ref for smooth camera fly-to target
  const flyTargetRef = useRef<{
    pos: THREE.Vector3;
    lookAt: THREE.Vector3;
    active: boolean;
  }>({
    pos: new THREE.Vector3(0.5, 13.8, 16.2),
    lookAt: new THREE.Vector3(0.0, 1.3, 0.2),
    active: false,
  });

  // Load verified AWS Open Data Terrarium DEM grid
  useEffect(() => {
    let cancelled = false;
    setDemError(null);
    void fetchDistrictDemGrid(districtCode)
      .then((grid) => {
        if (!cancelled) setDem(grid);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setDemError(
            err instanceof Error ? err.message : "Unable to load verified elevation DEM grid."
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [districtCode]);

  const activeScenario = useMemo(
    () => scenarios.find((s) => s.id === activeScenarioId) ?? null,
    [scenarios, activeScenarioId]
  );

  // Derive real live OR simulated freezing-level & snowfall metrics
  const climateMetrics = useMemo(() => {
    const freezeVals = weather
      .map((w) => w.latest_snapshot?.freezing_level_m)
      .filter((v): v is number => typeof v === "number");
    const liveFreeze =
      freezeVals.length > 0
        ? Math.round(freezeVals.reduce((a, b) => a + b, 0) / freezeVals.length)
        : null;
    const liveSnow24 = weather.reduce(
      (maxV, w) => Math.max(maxV, w.latest_snapshot?.next_24h_snowfall_cm ?? 0),
      0
    );

    if (activeScenario) {
      const p = activeScenario.parameters as Record<string, unknown>;
      const tempDrop = typeof p.temperature_delta_c === "number" ? p.temperature_delta_c : -10;
      const snowOverride =
        typeof p.snowfall_24h_cm_override === "number" ? p.snowfall_24h_cm_override : 35;
      // Lapse rate ~150m drop in freezing level per -1°C
      const simFreeze = Math.max(1600, (liveFreeze ?? 3900) + tempDrop * 120);
      return {
        freezingLevelM: Math.round(simFreeze),
        stormSnowfallCm: snowOverride,
        isSimulated: true,
      };
    }

    return {
      freezingLevelM: liveFreeze,
      stormSnowfallCm: liveSnow24,
      isSimulated: false,
    };
  }, [weather, activeScenario]);

  const scenarioClosedPasses = useMemo(() => {
    const set = new Set<string>();
    for (const p of passes) {
      if (p.operational_status === "closed") set.add(p.code);
    }
    if (activeScenario) {
      const p = activeScenario.parameters as Record<string, unknown>;
      if (Array.isArray(p.closed_pass_codes)) {
        for (const code of p.closed_pass_codes) {
          if (typeof code === "string") set.add(code);
        }
      }
    }
    return set;
  }, [passes, activeScenario]);

  const isolatedCodes = useMemo(() => {
    const set = new Set<string>();
    if (activeScenario) {
      for (const code of activeScenario.diff_summary.newly_isolated_settlements) {
        set.add(code);
      }
    }
    return set;
  }, [activeScenario]);

  function flyToPreset(preset: CameraPreset) {
    setActivePreset(preset.id);
    flyTargetRef.current = {
      pos: new THREE.Vector3(...preset.position),
      lookAt: new THREE.Vector3(...preset.target),
      active: true,
    };
  }

  // Main Three.js Scene Lifecycle
  useEffect(() => {
    const container = mountRef.current;
    if (!container || !dem) return;

    const reducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        powerPreference: "high-performance",
      });
    } catch {
      setWebglError("WebGL 3D rendering is unavailable in this browser environment.");
      return;
    }

    setWebglError(null);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(container.clientWidth || 800, container.clientHeight || 500);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xf4f3ee);
    scene.fog = new THREE.Fog(0xf4f3ee, 32, 62);

    const camera = new THREE.PerspectiveCamera(
      40,
      (container.clientWidth || 800) / (container.clientHeight || 500),
      0.1,
      120
    );
    camera.position.set(0.5, 13.8, 16.2);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.maxPolarAngle = Math.PI * 0.46;
    controls.minPolarAngle = 0.18;
    controls.minDistance = 5.5;
    controls.maxDistance = 36;
    controls.target.set(0.0, 1.3, 0.2);

    // Stop camera fly-to if user drags manually
    const onControlStart = () => {
      flyTargetRef.current.active = false;
    };
    controls.addEventListener("start", onControlStart);

    // Sunlit Himalayan Daylight Rig (Warm Morning Sun + Sky Hemisphere)
    const hemi = new THREE.HemisphereLight(0xfffef8, 0xc9cbb8, 1.05);
    scene.add(hemi);

    const sun = new THREE.DirectionalLight(0xfff7e6, 1.55);
    sun.position.set(16, 22, 12);
    scene.add(sun);

    const fill = new THREE.DirectionalLight(0xdbeafe, 0.45);
    fill.position.set(-14, 10, -10);
    scene.add(fill);

    // 1. Displaced Real-DEM 3D Terrain Mesh (13,824 verified AWS vertices)
    const terrainGeom = new THREE.PlaneGeometry(
      BOARD_WIDTH,
      BOARD_DEPTH,
      dem.cols - 1,
      dem.rows - 1
    );
    terrainGeom.rotateX(-Math.PI / 2);

    const posAttr = terrainGeom.attributes.position as THREE.BufferAttribute;
    for (let i = 0; i < posAttr.count; i++) {
      const elev = dem.elevations_m[i] ?? dem.min_elevation_m;
      posAttr.setY(i, elevationToWorldY(elev, exaggeration));
    }
    posAttr.needsUpdate = true;
    terrainGeom.computeVertexNormals();

    const terrainTex = buildTerrainTexture(dem, {
      showContours,
      showSnowline,
      freezingLevelM: climateMetrics.freezingLevelM,
      stormSnowfallCm: climateMetrics.stormSnowfallCm,
    });

    const terrainMat = new THREE.MeshStandardMaterial({
      map: terrainTex,
      roughness: 0.88,
      metalness: 0.02,
    });
    const terrainMesh = new THREE.Mesh(terrainGeom, terrainMat);
    scene.add(terrainMesh);

    // Architectural Cutaway Plinth Skirt
    const plinthGeom = buildPlinthGeometry(dem, exaggeration);
    const plinthMat = new THREE.MeshStandardMaterial({
      color: 0xe3e1d8,
      roughness: 0.95,
      side: THREE.DoubleSide,
    });
    const plinthMesh = new THREE.Mesh(plinthGeom, plinthMat);
    scene.add(plinthMesh);

    // Clean Base Plate Border
    const baseGeom = new THREE.BoxGeometry(BOARD_WIDTH + 0.12, 0.08, BOARD_DEPTH + 0.12);
    const baseMat = new THREE.MeshStandardMaterial({ color: 0xc8ccb8, roughness: 0.9 });
    const baseMesh = new THREE.Mesh(baseGeom, baseMat);
    baseMesh.position.y = -0.62;
    scene.add(baseMesh);

    // Track disposable resources for clean unmount
    const disposables: Array<{ dispose: () => void }> = [
      terrainGeom,
      terrainTex,
      terrainMat,
      plinthGeom,
      plinthMat,
      baseGeom,
      baseMat,
    ];

    // 2. Draped 3D Road Corridors + Settlement Beacons + Mountain Pass Pylons
    const isoByCode = new Map(isolation.map((i) => [i.settlement_code, i]));
    const labelAnchors: Array<{
      meta: Omit<ProjectedLabel, "x" | "y" | "visible">;
      worldPos: THREE.Vector3;
    }> = [];
    const clickableMeshes: THREE.Object3D[] = [];

    if (geojson) {
      for (const feat of geojson.features) {
        const layer = String(feat.properties.layer ?? "");
        if (layer === "road_segment" && feat.geometry.type === "LineString") {
          const coords = feat.geometry.coordinates as number[][];
          if (coords.length < 2) continue;

          // Subdivide road corridor smoothly onto exact DEM elevation
          const pts: THREE.Vector3[] = [];
          const steps = 16;
          for (let segIdx = 0; segIdx < coords.length - 1; segIdx++) {
            const [lon0, lat0] = coords[segIdx];
            const [lon1, lat1] = coords[segIdx + 1];
            for (let s = 0; s <= steps; s++) {
              if (segIdx > 0 && s === 0) continue;
              const t = s / steps;
              const lat = lat0 + (lat1 - lat0) * t;
              const lon = lon0 + (lon1 - lon0) * t;
              const wp = latLonToWorld3D(dem, lat, lon, exaggeration, 0.045);
              pts.push(new THREE.Vector3(wp.x, wp.y, wp.z));
            }
          }

          const passCode = feat.properties.pass_code ? String(feat.properties.pass_code) : null;
          const fromCode = String(feat.properties.from_node_code ?? "");
          const toCode = String(feat.properties.to_node_code ?? "");
          const rawStatus = String(feat.properties.operational_status ?? "unknown");
          const effectiveStatus =
            (passCode && scenarioClosedPasses.has(passCode)) ||
            scenarioClosedPasses.has(fromCode) ||
            scenarioClosedPasses.has(toCode)
              ? "closed"
              : rawStatus;

          const curve = new THREE.CatmullRomCurve3(pts);
          const tubeGeom = new THREE.TubeGeometry(
            curve,
            Math.max(12, pts.length),
            effectiveStatus === "closed" ? 0.062 : 0.042,
            6,
            false
          );
          const tubeMat = new THREE.MeshStandardMaterial({
            color: corridorColorHex(effectiveStatus),
            roughness: 0.45,
            metalness: 0.08,
          });
          const tubeMesh = new THREE.Mesh(tubeGeom, tubeMat);
          scene.add(tubeMesh);
          disposables.push(tubeGeom, tubeMat);
        } else if (layer === "mountain_pass" && feat.geometry.type === "Point") {
          const [lon, lat] = feat.geometry.coordinates as number[];
          const code = String(feat.properties.code);
          const name = String(feat.properties.name);
          const elev = Number(feat.properties.elevation_m);
          const isTunnel = Boolean(feat.properties.is_tunnel);
          const status = scenarioClosedPasses.has(code)
            ? "closed"
            : String(feat.properties.operational_status ?? "unknown");

          const ground = latLonToWorld3D(dem, lat, lon, exaggeration, 0.02);
          const stemHeight = 0.46;

          const stemGeom = new THREE.CylinderGeometry(0.015, 0.015, stemHeight, 6);
          const stemMat = new THREE.MeshStandardMaterial({ color: corridorColorHex(status) });
          const stem = new THREE.Mesh(stemGeom, stemMat);
          stem.position.set(ground.x, ground.y + stemHeight / 2, ground.z);
          scene.add(stem);

          const diamondGeom = new THREE.OctahedronGeometry(0.16, 0);
          const diamondMat = new THREE.MeshStandardMaterial({
            color: corridorColorHex(status),
            roughness: 0.35,
          });
          const diamond = new THREE.Mesh(diamondGeom, diamondMat);
          diamond.position.set(ground.x, ground.y + stemHeight + 0.08, ground.z);
          scene.add(diamond);
          disposables.push(stemGeom, stemMat, diamondGeom, diamondMat);

          labelAnchors.push({
            meta: {
              id: `pass-${code}`,
              kind: "pass",
              code,
              name,
              elevationM: elev,
              score: null,
              status,
              isTunnel,
            },
            worldPos: new THREE.Vector3(ground.x, ground.y + stemHeight + 0.28, ground.z),
          });
        } else if (layer === "settlement" && feat.geometry.type === "Point") {
          const [lon, lat] = feat.geometry.coordinates as number[];
          const code = String(feat.properties.code);
          const name = String(feat.properties.name);
          const elev = Number(feat.properties.elevation_m);
          const iso = isoByCode.get(code);
          const isIsolated = isolatedCodes.has(code);
          const isSelected = selectedSettlementCode === code;

          const ground = latLonToWorld3D(dem, lat, lon, exaggeration, 0.02);
          const stemHeight = isSelected ? 0.62 : 0.44;
          const color = riskColorHex(iso?.risk_band, isIsolated);

          const stemGeom = new THREE.CylinderGeometry(0.018, 0.018, stemHeight, 8);
          const stemMat = new THREE.MeshStandardMaterial({
            color: isSelected ? 0x0d0f0e : color,
          });
          const stem = new THREE.Mesh(stemGeom, stemMat);
          stem.position.set(ground.x, ground.y + stemHeight / 2, ground.z);
          scene.add(stem);

          const sphereGeom = new THREE.SphereGeometry(isSelected ? 0.19 : 0.145, 16, 12);
          const sphereMat = new THREE.MeshStandardMaterial({
            color: isSelected ? 0x0d0f0e : color,
            roughness: 0.3,
          });
          const sphere = new THREE.Mesh(sphereGeom, sphereMat);
          sphere.position.set(ground.x, ground.y + stemHeight + 0.08, ground.z);
          sphere.userData = { settlementCode: code };
          scene.add(sphere);
          clickableMeshes.push(sphere);
          disposables.push(stemGeom, stemMat, sphereGeom, sphereMat);

          if (isIsolated || isSelected) {
            const ringGeom = new THREE.RingGeometry(0.24, 0.34, 24);
            ringGeom.rotateX(-Math.PI / 2);
            const ringMat = new THREE.MeshBasicMaterial({
              color: isIsolated ? 0xb42318 : 0x0d0f0e,
              side: THREE.DoubleSide,
              transparent: true,
              opacity: 0.78,
            });
            const ring = new THREE.Mesh(ringGeom, ringMat);
            ring.position.set(ground.x, ground.y + 0.06, ground.z);
            scene.add(ring);
            disposables.push(ringGeom, ringMat);
          }

          labelAnchors.push({
            meta: {
              id: `set-${code}`,
              kind: "settlement",
              code,
              name,
              elevationM: elev,
              score: iso ? Math.round(iso.risk_score) : null,
              band: iso?.risk_band,
              isIsolated,
            },
            worldPos: new THREE.Vector3(ground.x, ground.y + stemHeight + 0.32, ground.z),
          });
        }
      }
    }

    // 3. Physically Grounded Storm Snowfall Particles (ONLY when snowfall > 0 & !reducedMotion)
    let snowPoints: THREE.Points | null = null;
    if (climateMetrics.stormSnowfallCm > 0.5) {
      const count = Math.min(900, Math.max(180, Math.round(climateMetrics.stormSnowfallCm * 14)));
      const snowPos = new Float32Array(count * 3);
      for (let i = 0; i < count; i++) {
        snowPos[i * 3] = (Math.random() - 0.5) * BOARD_WIDTH;
        snowPos[i * 3 + 1] = 1.2 + Math.random() * 6.5;
        snowPos[i * 3 + 2] = (Math.random() - 0.5) * BOARD_DEPTH;
      }
      const snowGeom = new THREE.BufferGeometry();
      snowGeom.setAttribute("position", new THREE.BufferAttribute(snowPos, 3));
      const snowMat = new THREE.PointsMaterial({
        color: 0xffffff,
        size: 0.09,
        transparent: true,
        opacity: 0.85,
      });
      snowPoints = new THREE.Points(snowGeom, snowMat);
      scene.add(snowPoints);
      disposables.push(snowGeom, snowMat);
    }

    // Raycast click picking on 3D settlement beacons
    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const handlePointerClick = (ev: MouseEvent) => {
      if (!onSelectSettlement) return;
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(clickableMeshes, false);
      const code = hits[0]?.object?.userData?.settlementCode as string | undefined;
      if (code) onSelectSettlement(code);
    };
    renderer.domElement.addEventListener("click", handlePointerClick);

    // ResizeObserver for crisp responsive framing
    const ro = new ResizeObserver(() => {
      const w = container.clientWidth || 800;
      const h = container.clientHeight || 500;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    ro.observe(container);

    // Animation loop + throttled 3D->2D HTML label projection
    const projVec = new THREE.Vector3();
    let frameCount = 0;
    const animate = () => {
      frameCount += 1;
      if (flyTargetRef.current.active) {
        const alpha = reducedMotion ? 1.0 : 0.09;
        camera.position.lerp(flyTargetRef.current.pos, alpha);
        controls.target.lerp(flyTargetRef.current.lookAt, alpha);
        if (
          camera.position.distanceTo(flyTargetRef.current.pos) < 0.08 &&
          controls.target.distanceTo(flyTargetRef.current.lookAt) < 0.08
        ) {
          flyTargetRef.current.active = false;
        }
      }

      if (snowPoints && !reducedMotion) {
        const arr = snowPoints.geometry.attributes.position as THREE.BufferAttribute;
        for (let i = 0; i < arr.count; i++) {
          let y = arr.getY(i) - 0.028;
          let x = arr.getX(i) + 0.008;
          if (y < 0.4) y = 7.4;
          if (x > BOARD_WIDTH / 2) x = -BOARD_WIDTH / 2;
          arr.setXY(i, x, y);
        }
        arr.needsUpdate = true;
      }

      controls.update();
      renderer.render(scene, camera);

      // Update projected HTML overlays every 2 frames for silky performance
      if (frameCount % 2 === 0 || frameCount <= 3) {
        const w = container.clientWidth || 800;
        const h = container.clientHeight || 500;
        const nextLabels: ProjectedLabel[] = labelAnchors.map(({ meta, worldPos }) => {
          projVec.copy(worldPos).project(camera);
          const inFront = projVec.z >= -1 && projVec.z <= 1;
          const sx = (projVec.x * 0.5 + 0.5) * w;
          const sy = (-projVec.y * 0.5 + 0.5) * h;
          const inBounds = inFront && sx >= 24 && sx <= w - 24 && sy >= 18 && sy <= h - 18;
          return { ...meta, x: sx, y: sy, visible: inBounds };
        });
        setLabels(nextLabels);
      }
    };
    renderer.setAnimationLoop(animate);

    return () => {
      renderer.setAnimationLoop(null);
      ro.disconnect();
      controls.removeEventListener("start", onControlStart);
      renderer.domElement.removeEventListener("click", handlePointerClick);
      controls.dispose();
      for (const item of disposables) item.dispose();
      renderer.dispose();
    };
  }, [
    dem,
    geojson,
    isolation,
    exaggeration,
    showContours,
    showSnowline,
    climateMetrics,
    scenarioClosedPasses,
    isolatedCodes,
    selectedSettlementCode,
    onSelectSettlement,
  ]);

  return (
    <div className="overflow-hidden rounded-2xl border border-canvas-border bg-white shadow-instrument">
      {/* Top Instrument Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-canvas-border bg-canvas-rail/70 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <Mountain className="h-4 w-4 text-sepal-ink" />
          <span className="text-xs font-semibold text-ink-primary">
            3D Himalayan Terrain Digital Twin
          </span>
          {dem && (
            <span className="hidden font-mono text-[11px] tabular-nums text-ink-muted sm:inline">
              AWS DEM · {Math.round(dem.min_elevation_m)}–{Math.round(dem.max_elevation_m)}m ·{" "}
              {(dem.rows * dem.cols).toLocaleString()} pts
            </span>
          )}
          <ProvenanceBadge provenance={climateMetrics.isSimulated ? "synthetic" : "verified"} />
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {scenarios.length > 0 && onSelectScenarioId && (
            <select
              aria-label="3D Scenario Overlay"
              value={activeScenarioId ?? ""}
              onChange={(e) => onSelectScenarioId(e.target.value || null)}
              className="min-h-[34px] rounded-lg border border-canvas-border bg-white px-2.5 text-xs font-semibold text-ink-primary"
            >
              <option value="">Live Operational State</option>
              {scenarios.map((s) => (
                <option key={s.id} value={s.id}>
                  Synthetic: {s.name}
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={() => setShowContours((v) => !v)}
            className={`btn-press inline-flex min-h-[34px] items-center gap-1 rounded-lg border px-2.5 text-[11px] font-semibold ${
              showContours
                ? "border-sepal bg-sepal-soft text-sepal-ink"
                : "border-canvas-border bg-white text-ink-secondary"
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            250m Contours
          </button>
          <button
            type="button"
            onClick={() => setShowSnowline((v) => !v)}
            className={`btn-press inline-flex min-h-[34px] items-center gap-1 rounded-lg border px-2.5 text-[11px] font-semibold ${
              showSnowline
                ? "border-signal-telemetryBorder bg-signal-telemetryBg text-signal-telemetry"
                : "border-canvas-border bg-white text-ink-secondary"
            }`}
          >
            <CloudSnow className="h-3.5 w-3.5" />
            Snowline
            {climateMetrics.freezingLevelM !== null && (
              <span className="font-mono tabular-nums">({climateMetrics.freezingLevelM}m)</span>
            )}
          </button>
        </div>
      </div>

      {/* Interactive 3D Viewport + Projected Tactical Labels */}
      <div className={`relative w-full bg-[#F4F3EE] ${heightClass}`}>
        {demError || webglError ? (
          <div className="flex h-full flex-col items-center justify-center p-6 text-center text-xs text-ink-secondary">
            <Mountain className="h-8 w-8 text-sepal-ink" />
            <p className="mt-2 font-semibold text-ink-primary">3D Terrain Board Unavailable</p>
            <p className="mt-1 max-w-md">{demError ?? webglError}</p>
          </div>
        ) : !dem ? (
          <div className="flex h-full items-center justify-center text-xs font-medium text-ink-secondary">
            Loading verified AWS Open Data elevation mesh...
          </div>
        ) : (
          <>
            <div
              ref={mountRef}
              className="h-full w-full cursor-grab active:cursor-grabbing"
              aria-label="Interactive 3D Himalayan elevation terrain board"
            />

            {/* Razor-Sharp Projected Tactical Labels */}
            <div className="pointer-events-none absolute inset-0 overflow-hidden">
              {labels.map((lbl) => {
                if (!lbl.visible) return null;
                if (lbl.kind === "pass") {
                  const closed = lbl.status === "closed";
                  return (
                    <div
                      key={lbl.id}
                      style={{
                        transform: `translate(${lbl.x}px, ${lbl.y}px) translate(-50%, -100%)`,
                      }}
                      className={`absolute left-0 top-0 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[10px] font-semibold shadow-sm ${
                        closed
                          ? "border-signal-critical bg-signal-critical text-white"
                          : "border-sepal-rule bg-white/90 text-sepal-ink"
                      }`}
                    >
                      {lbl.isTunnel ? "T" : "▲"} {lbl.name.split(" (")[0]}{" "}
                      <span className="font-mono text-[9px] tabular-nums opacity-85">
                        {lbl.elevationM}m
                      </span>
                    </div>
                  );
                }

                const isSelected = selectedSettlementCode === lbl.code;
                return (
                  <button
                    key={lbl.id}
                    type="button"
                    onClick={() => onSelectSettlement?.(lbl.code)}
                    style={{
                      transform: `translate(${lbl.x}px, ${lbl.y}px) translate(-50%, -100%)`,
                    }}
                    className={`pointer-events-auto absolute left-0 top-0 inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[10px] font-semibold shadow-sm transition-colors ${
                      isSelected
                        ? "border-[#0D0F0E] bg-[#0D0F0E] text-white"
                        : lbl.isIsolated
                          ? "border-signal-critical bg-signal-criticalBg text-signal-critical"
                          : "border-canvas-border bg-white/92 text-ink-primary hover:border-[#0D0F0E]"
                    }`}
                  >
                    <span>{lbl.name}</span>
                    {lbl.score !== null && (
                      <span className="font-mono text-[9px] tabular-nums opacity-85">
                        {lbl.score}
                      </span>
                    )}
                    {lbl.isIsolated && (
                      <span className="rounded bg-signal-critical px-1 text-[8px] font-bold uppercase text-white">
                        CUT OFF
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            {/* Bottom-Left Tactical Camera Presets */}
            <div className="pointer-events-auto absolute bottom-3 left-3 flex flex-wrap items-center gap-1.5 rounded-xl border border-canvas-border bg-white/92 p-1.5 shadow-sm backdrop-blur">
              <Compass className="ml-1 h-3.5 w-3.5 text-sepal-ink" />
              {CAMERA_PRESETS.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  onClick={() => flyToPreset(preset)}
                  className={`btn-press rounded-lg px-2 py-1 text-[11px] font-semibold transition-colors ${
                    activePreset === preset.id
                      ? "bg-[#0D0F0E] text-white"
                      : "text-ink-secondary hover:bg-sepal-soft hover:text-ink-primary"
                  }`}
                >
                  {preset.label}
                </button>
              ))}
              <button
                type="button"
                aria-label="Reset camera"
                onClick={() => flyToPreset(CAMERA_PRESETS[0])}
                className="btn-press rounded-lg p-1 text-ink-secondary hover:bg-sepal-soft hover:text-ink-primary"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            </div>

            {/* Bottom-Right Vertical Relief Scale Control */}
            <div className="pointer-events-auto absolute bottom-3 right-3 hidden items-center gap-2 rounded-xl border border-canvas-border bg-white/92 px-3 py-1.5 text-[11px] shadow-sm backdrop-blur sm:flex">
              <Eye className="h-3.5 w-3.5 text-sepal-ink" />
              <label htmlFor="terrain-relief" className="font-semibold text-ink-secondary">
                Relief
              </label>
              <input
                id="terrain-relief"
                type="range"
                min={1.0}
                max={3.5}
                step={0.1}
                value={exaggeration}
                onChange={(e) => setExaggeration(Number(e.target.value))}
                className="w-20 accent-[#0D0F0E]"
              />
              <span className="w-8 font-mono font-semibold tabular-nums text-ink-primary">
                {exaggeration.toFixed(1)}×
              </span>
            </div>
          </>
        )}
      </div>

      {/* Verified Elevation Provenance & Legend Footer */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-canvas-border bg-canvas-ground px-4 py-2 text-[11px] text-ink-secondary">
        <span>
          Drag to orbit · Scroll to zoom · Click any settlement pin to inspect survival runway.
        </span>
        <span className="font-mono text-[10px] text-ink-muted">
          DEM: Registry of Open Data on AWS (Terrarium SRTM/ALOS)
          {climateMetrics.isSimulated ? " · Overlay: Synthetic Digital Twin" : ""}
        </span>
      </div>
    </div>
  );
}

export default HimalayanTerrain3D;
