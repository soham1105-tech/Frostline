import { lazy, Suspense, useState, type FormEvent } from "react";
import { CloudSnow, GitCompare, Play, ShieldAlert } from "lucide-react";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import {
  EmptyInstrumentState,
  PrimaryButton,
  TopographicBackdrop,
} from "@/components/ui/Primitives";

const HimalayanTerrain3D = lazy(() => import("@/components/HimalayanTerrain3D"));
import {
  ApiClientError,
  compareScenarios,
  runScenario,
  type DistrictNetworkGeoJson,
  type IsolationItem,
  type MountainPassItem,
  type SimulationRunItem,
  type WeatherLatestItem,
} from "@/lib/api";

interface DigitalTwinWorkspaceProps {
  accessToken: string;
  districtCode: string;
  geojson?: DistrictNetworkGeoJson | null;
  weather?: WeatherLatestItem[];
  isolation?: IsolationItem[];
  passes: MountainPassItem[];
  scenarios: SimulationRunItem[];
  onScenarioCreated: (run: SimulationRunItem) => void;
}

export function DigitalTwinWorkspace({
  accessToken,
  districtCode,
  geojson = null,
  weather = [],
  isolation = [],
  passes,
  scenarios,
  onScenarioCreated,
}: DigitalTwinWorkspaceProps) {
  const [name, setName] = useState("3-Day Heavy Snowstorm + Pass Closure");
  const [durationHours, setDurationHours] = useState(72);
  const [snowfall24h, setSnowfall24h] = useState(40);
  const [tempDelta, setTempDelta] = useState(-15);
  const [windGusts, setWindGusts] = useState(65);
  const [closedPasses, setClosedPasses] = useState<string[]>(["PASS-KUNZUM"]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active3dScenarioId, setActive3dScenarioId] = useState<string | null>(
    scenarios[0]?.id ?? null
  );
  const [selectedForCompare, setSelectedForCompare] = useState<string[]>([]);
  const [comparison, setComparison] = useState<Array<{
    run_id: string;
    name: string;
    duration_hours: number;
    newly_isolated_count: number;
    newly_critical_risk_count: number;
    mean_risk_score_delta: number;
  }> | null>(null);

  function togglePass(code: string) {
    setClosedPasses((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]
    );
  }

  async function handleRun(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setRunning(true);
    setError(null);
    try {
      const created = await runScenario(accessToken, {
        district_code: districtCode,
        name: name.trim(),
        duration_hours: durationHours,
        snowfall_24h_cm_override: snowfall24h,
        temperature_delta_c: tempDelta,
        wind_gusts_kmh_override: windGusts,
        closed_pass_codes: closedPasses,
      });
      onScenarioCreated(created);
      setActive3dScenarioId(created.id);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Simulation failed.");
    } finally {
      setRunning(false);
    }
  }

  async function handleCompare() {
    if (selectedForCompare.length < 2) return;
    setError(null);
    try {
      const res = await compareScenarios(accessToken, selectedForCompare);
      setComparison(res.scenarios);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Comparison failed.");
    }
  }

  return (
    <div className="space-y-6">
      {/* Synthetic Sandbox Parameter Workbench */}
      <section className="relative overflow-hidden rounded-2xl border border-dashed border-slate-400 bg-white p-5 shadow-instrument sm:p-6">
        <TopographicBackdrop className="absolute inset-0 h-full w-full opacity-70" />
        <div className="relative flex flex-wrap items-start justify-between gap-3 border-b border-canvas-border pb-4">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-canvas-border bg-canvas-rail text-ink-primary">
              <CloudSnow className="h-5 w-5 text-sepal-ink" />
            </div>
            <div>
              <p className="text-[11px] font-semibold text-sepal-ink">
                Practice Mode · Does Not Change Real Records
              </p>
              <h2 className="mt-0.5 font-serif text-2xl font-medium tracking-tight text-ink-primary">
                Storm Test
              </h2>
              <p className="mt-1 text-xs text-ink-secondary">
                Check what happens to villages and supplies if a heavy snowstorm hits or mountain
                passes close.
              </p>
            </div>
          </div>
          <ProvenanceBadge provenance="synthetic" />
        </div>

        <form onSubmit={handleRun} className="relative mt-5 space-y-5">
          {/* 1-Tap Quick Storm Presets so officers don't have to guess numbers */}
          <div>
            <p className="text-xs font-semibold text-ink-secondary">
              Quick Storm Presets (1 Tap to Fill)
            </p>
            <div className="mt-2 grid gap-2 sm:grid-cols-3">
              {[
                {
                  label: "Light Snow · 1 Day",
                  desc: "15 cm snow, -5°C, roads open",
                  name: "1-Day Moderate Snowfall",
                  hours: 24,
                  snow: 15,
                  temp: -5,
                  wind: 35,
                  passes: [] as string[],
                },
                {
                  label: "Heavy Blizzard · 3 Days",
                  desc: "40 cm snow, -15°C, Kunzum closed",
                  name: "3-Day Heavy Snowstorm + Pass Closure",
                  hours: 72,
                  snow: 40,
                  temp: -15,
                  wind: 65,
                  passes: ["PASS-KUNZUM"],
                },
                {
                  label: "Severe Cut-Off · 5 Days",
                  desc: "70 cm snow, -22°C, high passes closed",
                  name: "5-Day Severe Storm + High Passes Closed",
                  hours: 120,
                  snow: 70,
                  temp: -22,
                  wind: 85,
                  passes: ["PASS-KUNZUM", "PASS-ROHTANG", "PASS-BARALACHA"],
                },
              ].map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  onClick={() => {
                    setName(preset.name);
                    setDurationHours(preset.hours);
                    setSnowfall24h(preset.snow);
                    setTempDelta(preset.temp);
                    setWindGusts(preset.wind);
                    setClosedPasses(preset.passes);
                  }}
                  className="btn-press rounded-xl border border-canvas-border bg-canvas-ground p-3 text-left transition-colors hover:border-[#0D0F0E] hover:bg-sepal-soft/60"
                >
                  <p className="text-xs font-semibold text-ink-primary">{preset.label}</p>
                  <p className="mt-0.5 text-[11px] text-ink-secondary">{preset.desc}</p>
                </button>
              ))}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-6">
            <div className="sm:col-span-2 lg:col-span-2">
              <label className="block text-xs font-semibold text-ink-secondary">
                Test Name
              </label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1.5 min-h-[46px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-ink-secondary">
                How Long
              </label>
              <select
                value={durationHours}
                onChange={(e) => setDurationHours(Number(e.target.value))}
                className="mt-1.5 min-h-[46px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm tabular-nums text-ink-primary"
              >
                {[24, 48, 72, 120, 168].map((h) => (
                  <option key={h} value={h}>
                    {h}h ({h / 24}d)
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-ink-secondary">
                Daily Snow (cm)
              </label>
              <input
                type="number"
                min={0}
                max={200}
                value={snowfall24h}
                onChange={(e) => setSnowfall24h(Number(e.target.value))}
                className="mt-1.5 min-h-[46px] w-full rounded-xl border border-canvas-border bg-white px-3.5 font-mono text-sm tabular-nums text-ink-primary"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-ink-secondary">
                Temp Change (°C)
              </label>
              <input
                type="number"
                min={-35}
                max={15}
                value={tempDelta}
                onChange={(e) => setTempDelta(Number(e.target.value))}
                className="mt-1.5 min-h-[46px] w-full rounded-xl border border-canvas-border bg-white px-3.5 font-mono text-sm tabular-nums text-ink-primary"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-ink-secondary">
                Wind Speed (km/h)
              </label>
              <input
                type="number"
                min={0}
                max={180}
                value={windGusts}
                onChange={(e) => setWindGusts(Number(e.target.value))}
                className="mt-1.5 min-h-[46px] w-full rounded-xl border border-canvas-border bg-white px-3.5 font-mono text-sm tabular-nums text-ink-primary"
              />
            </div>
          </div>

          <div>
            <p className="text-xs font-semibold text-ink-secondary">
              Pick Mountain Passes to Close in This Test
            </p>
            <div className="mt-2 flex flex-wrap gap-2">
              {passes.map((p) => {
                const active = closedPasses.includes(p.code);
                return (
                  <button
                    key={p.code}
                    type="button"
                    onClick={() => togglePass(p.code)}
                    className={`btn-press min-h-[42px] rounded-xl border px-3.5 text-xs font-semibold transition-colors ${
                      active
                        ? "border-signal-critical bg-signal-criticalBg text-signal-critical"
                        : "border-canvas-border bg-canvas-ground text-ink-secondary hover:bg-canvas-rail hover:text-ink-primary"
                    }`}
                  >
                    {p.name}{" "}
                    <span className="font-mono text-[11px] tabular-nums opacity-80">
                      ({p.elevation_m}m)
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {error && (
            <p className="rounded-xl border border-signal-criticalBorder bg-signal-criticalBg px-3.5 py-2.5 text-xs font-semibold text-signal-critical">
              {error}
            </p>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-canvas-border pt-4">
            <p className="flex items-center gap-1.5 text-xs text-ink-secondary">
              <ShieldAlert className="h-3.5 w-3.5 text-sepal-ink" />
              <span>Saved as a practice test only — real village and road data stays untouched.</span>
            </p>
            <PrimaryButton type="submit" disabled={running}>
              <Play className="h-4 w-4" />
              {running ? "Running Test..." : "Run Storm Test"}
            </PrimaryButton>
          </div>
        </form>
      </section>

      {/* Live 3D Elevation-True Himalayan Digital Twin Terrain Board */}
      <Suspense
        fallback={
          <div className="flex h-[440px] items-center justify-center rounded-2xl border border-canvas-border bg-white text-xs text-ink-secondary shadow-instrument sm:h-[520px]">
            Loading 3D Mountain View...
          </div>
        }
      >
        <HimalayanTerrain3D
          districtCode={districtCode}
          geojson={geojson}
          passes={passes}
          weather={weather}
          isolation={isolation}
          scenarios={scenarios}
          activeScenarioId={active3dScenarioId}
          onSelectScenarioId={setActive3dScenarioId}
          heightClass="h-[440px] sm:h-[520px]"
          footerHint="Drag to rotate · Scroll to zoom · Preview how storms and closed passes affect villages."
        />
      </Suspense>

      {/* Saved Scenarios & Side-by-Side Comparison */}
      <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-canvas-border pb-4">
          <div>
            <h3 className="text-base font-semibold text-ink-primary">
              Saved Storm Tests{" "}
              <span className="font-mono text-xs font-normal tabular-nums text-ink-muted">
                ({scenarios.length})
              </span>
            </h3>
            <p className="text-xs text-ink-secondary">
              Tick two or more tests below to compare which storm puts more villages at risk.
            </p>
          </div>
          {selectedForCompare.length >= 2 && (
            <PrimaryButton type="button" onClick={() => void handleCompare()}>
              <GitCompare className="h-4 w-4" />
              Compare Selected ({selectedForCompare.length})
            </PrimaryButton>
          )}
        </div>

        {scenarios.length === 0 ? (
          <div className="mt-4">
            <EmptyInstrumentState
              icon={<CloudSnow className="h-5 w-5" />}
              title="No storm tests run yet"
              description="Pick snowfall, cold, wind, and closed passes above to see which villages could be cut off."
            />
          </div>
        ) : (
          <div className="mt-4 divide-y divide-canvas-border rounded-xl border border-canvas-border">
            {scenarios.map((run) => {
              const checked = selectedForCompare.includes(run.id);
              return (
                <div
                  key={run.id}
                  className={`p-4 transition-colors ${checked ? "bg-sepal-soft/55" : "bg-white"}`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label className="flex cursor-pointer items-center gap-2.5 text-sm font-semibold text-ink-primary">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setSelectedForCompare((prev) =>
                            prev.includes(run.id)
                              ? prev.filter((id) => id !== run.id)
                              : [...prev.slice(-4), run.id]
                          )
                        }
                        className="h-4 w-4 rounded accent-[#0D0F0E]"
                      />
                      <span>{run.name}</span>
                    </label>
                    <ProvenanceBadge provenance="synthetic" />
                  </div>
                  <div className="mt-2.5 grid gap-2 text-xs text-ink-secondary sm:grid-cols-2">
                    <span>
                      Villages cut off:{" "}
                      <strong className="text-ink-primary">
                        {run.diff_summary.newly_isolated_settlements.join(", ") || "None"}
                      </strong>
                    </span>
                    <span className="tabular-nums">
                      Average risk increase:{" "}
                      <strong className="font-mono text-ink-primary">
                        +{run.diff_summary.mean_risk_score_delta} pts
                      </strong>
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {comparison && (
          <div className="mt-5 overflow-x-auto rounded-xl border border-dashed border-slate-400 bg-canvas-ground p-4">
            <div className="flex items-center justify-between gap-2">
              <h4 className="text-xs font-semibold text-ink-primary">
                Compare Storm Tests
              </h4>
              <ProvenanceBadge provenance="synthetic" />
            </div>
            <table className="mt-3 w-full text-left text-xs">
              <thead>
                <tr className="border-b border-canvas-border text-[11px] uppercase tracking-wider text-ink-secondary">
                  <th className="py-2 pr-3 font-semibold">Test Name</th>
                  <th className="py-2 pr-3 font-semibold">Duration</th>
                  <th className="py-2 pr-3 font-semibold">Villages Cut Off</th>
                  <th className="py-2 pr-3 font-semibold">High-Risk Villages</th>
                  <th className="py-2 font-semibold">Risk Increase</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-canvas-border/70">
                {comparison.map((c) => (
                  <tr key={c.run_id}>
                    <td className="py-2.5 pr-3 font-semibold text-ink-primary">{c.name}</td>
                    <td className="py-2.5 pr-3 font-mono tabular-nums">{c.duration_hours}h</td>
                    <td className="py-2.5 pr-3 font-mono tabular-nums">{c.newly_isolated_count}</td>
                    <td className="py-2.5 pr-3 font-mono tabular-nums">
                      {c.newly_critical_risk_count}
                    </td>
                    <td className="py-2.5 font-mono font-semibold tabular-nums text-signal-critical">
                      +{c.mean_risk_score_delta}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
