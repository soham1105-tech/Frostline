import type { DataProvenance } from "@/lib/provenance";
import type { OfflineReportPayload } from "@/lib/offlineOutbox";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000/api/v1";

export type UserRole = "citizen" | "field_responder" | "commander" | "admin";

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  district_code: string | null;
  is_active: boolean;
  created_at: string;
}

export interface AuthTokenResponse {
  token_type: string;
  access_token: string;
  refresh_token: string;
  expires_in_seconds: number;
  user: UserProfile;
}

export interface HealthResponse {
  status: string;
  service: string;
  environment: string;
  operational_district: {
    code: string;
    name: string;
    headquarters?: string;
    region_code?: string;
    region: string;
    provenance: DataProvenance;
  };
}

export interface ReadinessResponse {
  status: string;
  checks: {
    database: { status: string };
    postgis: { status: string; version?: string };
    error?: string;
  };
}

export interface AuditVerificationResponse {
  valid: boolean;
  records: number;
  final_hash: string | null;
  failed_sequence_no: number | null;
  reason: string | null;
}

export interface SettlementItem {
  code: string;
  district_code: string;
  name: string;
  valley: string;
  settlement_type: string;
  latitude: number;
  longitude: number;
  elevation_m: number;
  provenance: DataProvenance;
  source: string;
}

export interface MountainPassItem {
  code: string;
  district_code: string;
  name: string;
  highway_ref: string;
  is_tunnel: boolean;
  latitude: number;
  longitude: number;
  elevation_m: number;
  operational_status: "unknown" | "open" | "restricted" | "closed";
  status_provenance: DataProvenance | null;
  status_source: string | null;
  status_updated_at: string | null;
  provenance: DataProvenance;
}

export interface GeoJsonFeature {
  type: "Feature";
  id: string;
  geometry: {
    type: "Point" | "LineString";
    coordinates: number[] | number[][];
  };
  properties: Record<string, unknown>;
}

export interface DistrictNetworkGeoJson {
  type: "FeatureCollection";
  metadata: {
    district_code: string;
    district_name: string;
    feature_count: number;
    geometry_provenance: DataProvenance;
  };
  features: GeoJsonFeature[];
}

export interface WeatherLatestItem {
  settlement_code: string;
  settlement_name: string;
  valley: string;
  elevation_m: number;
  freshness_status: "fresh" | "stale" | "expired" | "unavailable";
  age_minutes: number | null;
  latest_snapshot: {
    provenance: DataProvenance;
    observation_type: string;
    is_forecast: boolean;
    temperature_c: number;
    apparent_temperature_c: number | null;
    snowfall_cm: number;
    snow_depth_m: number | null;
    wind_speed_kmh: number;
    wind_gusts_kmh: number | null;
    freezing_level_m: number | null;
    next_24h_snowfall_cm: number | null;
    next_24h_min_temp_c: number | null;
    fetched_at: string;
  } | null;
}

export interface IsolationItem {
  settlement_code: string;
  settlement_name: string;
  valley: string;
  elevation_m: number;
  risk_score: number;
  risk_band: "low" | "moderate" | "high" | "critical";
  isolation_likelihood: string;
  confidence: number;
  provenance: DataProvenance;
  critical_road_dependencies: string[];
  data_limitations: string[];
  weather_freshness: string;
  evaluated_at: string;
}

export interface SettlementSurvivalItem {
  settlement_code: string;
  settlement_name: string;
  overall_status: string;
  min_days_of_supply: number | null;
  ambient_temp_c: number | null;
  provenance: DataProvenance;
  missing_inputs: string[];
  data_limitations: string[];
  categories: Array<{
    category: string;
    unit: string;
    current_quantity: number | null;
    daily_burn_rate: number | null;
    thermal_multiplier: number;
    days_of_supply_remaining: number | null;
    shortage_status: string;
    freeze_risk: boolean;
  }>;
}

export interface PriorityItem {
  rank: number;
  settlement_code: string;
  settlement_name: string;
  valley: string;
  priority_score: number;
  isolation_risk_score: number;
  min_days_of_supply: number | null;
  overall_survival_status: string;
  total_population: number | null;
  vulnerable_population_count: number | null;
  data_limitations: string[];
}

export interface StagingPlanResponse {
  district_code: string;
  target_days_coverage: number;
  decision_status: string;
  requires_human_approval: boolean;
  advisory_notice: string;
  closed_passes: string[];
  recommendations: Array<{
    settlement_code: string;
    settlement_name: string;
    category: string;
    unit: string;
    deficit_quantity: number;
    recommended_quantity: number;
    unmet_quantity: number;
    source_depot_code: string | null;
    source_depot_name: string | null;
    route_passable: boolean;
    route_distance_km: number | null;
    action_note: string;
  }>;
}

export interface SimulationRunItem {
  id: string;
  district_code: string;
  name: string;
  description: string | null;
  scenario_hash: string;
  provenance: "synthetic";
  is_simulated: true;
  parameters: Record<string, unknown>;
  diff_summary: {
    newly_isolated_settlements: string[];
    newly_critical_risk_settlements: string[];
    newly_critical_shortage_settlements: string[];
    mean_risk_score_delta: number;
  };
  settlement_results: Array<{
    settlement_code: string;
    settlement_name: string;
    baseline_risk_score: number;
    scenario_risk_score: number;
    risk_score_delta: number;
    baseline_reachable: boolean;
    scenario_reachable: boolean;
    baseline_min_days_of_supply: number | null;
    scenario_min_days_of_supply: number | null;
    projected_critical_breach_hour: number | null;
  }>;
  created_at: string;
}

export interface OperationalAlertItem {
  id: string;
  settlement_code: string;
  alert_type: string;
  severity: string;
  status: string;
  title: string;
  explanation: string;
  provenance: DataProvenance;
  last_evaluated_at: string;
}

export interface OperationalActionItem {
  id: string;
  district_code: string;
  settlement_code: string;
  action_type: string;
  title: string;
  description: string;
  status: "open" | "acknowledged" | "dispatched" | "verified" | "closed";
  version: number;
  provenance: DataProvenance;
  created_at: string;
  updated_at: string;
}

export interface CommunityReportItem {
  id: string;
  district_code: string;
  settlement_code: string | null;
  reporter_user_id: string;
  idempotency_key: string;
  category: string;
  severity: string;
  title: string;
  description: string;
  latitude: number;
  longitude: number;
  verification_status: "unverified" | "community_corroborated" | "responder_verified" | "rejected";
  provenance: DataProvenance;
  confirm_count: number;
  deny_count: number;
  possible_duplicate_of_id: string | null;
  version: number;
  verification_notes: string | null;
  created_at: string;
  idempotent_replay?: boolean;
}

export interface CitizenWarningItem {
  id: string;
  kind: "operational_alert" | "road_pass_closure" | "weather_advisory";
  severity: string;
  settlement_code: string | null;
  title: string;
  guidance: string;
  provenance: DataProvenance;
  updated_at: string;
}

export interface AgentStatusResponse {
  status: "configured" | "unconfigured" | "unavailable";
  sdk: string;
  aws_region: string;
  model_id: string;
  credentials_present: boolean;
  reason: string | null;
  available_tools: string[];
}

export interface EvidenceRecord {
  tool_name: string;
  provenance: DataProvenance;
  source_ref: string;
  timestamp: string;
  confidence?: number | null;
  summary: string;
}

export interface AgentMessageItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  evidence: EvidenceRecord[];
  tool_calls: string[];
  model_id: string | null;
  status: string;
  provenance: DataProvenance;
  created_at: string;
}

export interface ConversationSummary {
  id: string;
  district_code: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: AgentMessageItem[];
}

export class ApiClientError extends Error {
  code: string;
  status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

async function parseResponse<T>(res: Response): Promise<T> {
  if (res.status === 204) {
    return undefined as T;
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const code = data?.error?.code ?? `http_${res.status}`;
    const message = data?.error?.message ?? res.statusText;
    throw new ApiClientError(code, message, res.status);
  }
  return data as T;
}

function authHeaders(accessToken: string, extra?: Record<string, string>): HeadersInit {
  return {
    Authorization: `Bearer ${accessToken}`,
    ...extra,
  };
}

export async function fetchHealth(): Promise<HealthResponse> {
  return parseResponse(await fetch(`${API_BASE_URL}/health`));
}

export async function fetchReadiness(): Promise<ReadinessResponse> {
  return parseResponse(await fetch(`${API_BASE_URL}/ready`));
}

export async function loginRequest(email: string, password: string): Promise<AuthTokenResponse> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    })
  );
}

export async function registerRequest(payload: {
  email: string;
  full_name: string;
  password: string;
  district_code: string;
}): Promise<AuthTokenResponse> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function refreshRequest(refreshToken: string): Promise<AuthTokenResponse> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    })
  );
}

export async function logoutRequest(accessToken: string, refreshToken: string): Promise<void> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/auth/logout`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify({ refresh_token: refreshToken }),
    })
  );
}

export async function verifyAuditLedger(accessToken: string): Promise<AuditVerificationResponse> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/audit/verify`, { headers: authHeaders(accessToken) })
  );
}

export async function fetchSettlements(districtCode: string): Promise<{ items: SettlementItem[] }> {
  return parseResponse(await fetch(`${API_BASE_URL}/geo/districts/${districtCode}/settlements`));
}

export async function fetchPasses(districtCode: string): Promise<{ items: MountainPassItem[] }> {
  return parseResponse(await fetch(`${API_BASE_URL}/geo/districts/${districtCode}/passes`));
}

export async function updatePassStatus(
  accessToken: string,
  passCode: string,
  payload: {
    operational_status: "unknown" | "open" | "restricted" | "closed";
    status_provenance: DataProvenance;
    status_source: string;
  }
): Promise<MountainPassItem> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/geo/passes/${passCode}/status`, {
      method: "PATCH",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    })
  );
}

export async function fetchNetworkGeoJson(districtCode: string): Promise<DistrictNetworkGeoJson> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/geo/districts/${districtCode}/network.geojson`)
  );
}

export async function fetchDistrictWeather(
  districtCode: string
): Promise<{ items: WeatherLatestItem[] }> {
  return parseResponse(await fetch(`${API_BASE_URL}/weather/districts/${districtCode}/latest`));
}

export async function triggerWeatherSync(
  accessToken: string,
  districtCode: string
): Promise<{ synced_count: number; failed_count: number }> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/weather/sync`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify({ district_code: districtCode }),
    })
  );
}

export async function fetchIsolationRankings(
  districtCode: string
): Promise<{ items: IsolationItem[] }> {
  return parseResponse(await fetch(`${API_BASE_URL}/isolation/districts/${districtCode}/rankings`));
}

export async function fetchDistrictShortages(
  districtCode: string
): Promise<SettlementSurvivalItem[]> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/resources/districts/${districtCode}/shortages`)
  );
}

export async function fetchDistrictPriorities(
  districtCode: string
): Promise<{ items: PriorityItem[] }> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/resources/districts/${districtCode}/priorities`)
  );
}

export async function fetchStagingPlan(
  accessToken: string,
  districtCode: string,
  targetDays = 14
): Promise<StagingPlanResponse> {
  return parseResponse(
    await fetch(
      `${API_BASE_URL}/resources/districts/${districtCode}/staging-plan?target_days=${targetDays}`,
      { headers: authHeaders(accessToken) }
    )
  );
}

export async function upsertSettlementDemographics(
  accessToken: string,
  settlementCode: string,
  payload: Record<string, unknown>
): Promise<unknown> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/resources/settlements/${settlementCode}/demographics`, {
      method: "PUT",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    })
  );
}

export async function upsertSettlementInventory(
  accessToken: string,
  settlementCode: string,
  payload: Record<string, unknown>
): Promise<unknown> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/resources/settlements/${settlementCode}/inventory`, {
      method: "PUT",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    })
  );
}

export async function listScenarios(
  accessToken: string,
  districtCode: string
): Promise<SimulationRunItem[]> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/twin/districts/${districtCode}/scenarios`, {
      headers: authHeaders(accessToken),
    })
  );
}

export async function runScenario(
  accessToken: string,
  payload: Record<string, unknown>
): Promise<SimulationRunItem> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/twin/scenarios`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    })
  );
}

export async function compareScenarios(
  accessToken: string,
  runIds: string[]
): Promise<{
  scenarios: Array<{
    run_id: string;
    name: string;
    duration_hours: number;
    newly_isolated_count: number;
    newly_critical_risk_count: number;
    mean_risk_score_delta: number;
  }>;
}> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/twin/scenarios/compare?run_ids=${runIds.join(",")}`, {
      headers: authHeaders(accessToken),
    })
  );
}

export async function evaluateAlerts(
  accessToken: string,
  districtCode: string
): Promise<{ active_alerts: OperationalAlertItem[]; created_count: number }> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/ops/districts/${districtCode}/alerts/evaluate`, {
      method: "POST",
      headers: authHeaders(accessToken),
    })
  );
}

export async function listAlerts(
  accessToken: string,
  districtCode: string
): Promise<OperationalAlertItem[]> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/ops/districts/${districtCode}/alerts`, {
      headers: authHeaders(accessToken),
    })
  );
}

export async function listActions(
  accessToken: string,
  districtCode: string
): Promise<OperationalActionItem[]> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/ops/districts/${districtCode}/actions`, {
      headers: authHeaders(accessToken),
    })
  );
}

export async function createAction(
  accessToken: string,
  payload: {
    district_code: string;
    settlement_code: string;
    action_type: string;
    title: string;
    description: string;
  }
): Promise<OperationalActionItem> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/ops/actions`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    })
  );
}

export async function transitionAction(
  accessToken: string,
  actionId: string,
  payload: {
    to_status: OperationalActionItem["status"];
    expected_version: number;
    notes: string;
    human_approval_confirmed: boolean;
  }
): Promise<OperationalActionItem> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/ops/actions/${actionId}/transition`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    })
  );
}

export async function submitCommunityReport(
  accessToken: string,
  payload: OfflineReportPayload,
  idempotencyKey: string
): Promise<CommunityReportItem> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/community/reports`, {
      method: "POST",
      headers: authHeaders(accessToken, {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      }),
      body: JSON.stringify(payload),
    })
  );
}

export async function listCommunityReports(
  accessToken: string,
  districtCode: string,
  mineOnly = false
): Promise<CommunityReportItem[]> {
  return parseResponse(
    await fetch(
      `${API_BASE_URL}/community/districts/${districtCode}/reports?mine_only=${mineOnly}`,
      { headers: authHeaders(accessToken) }
    )
  );
}

export async function validateCommunityReport(
  accessToken: string,
  reportId: string,
  vote: "confirm" | "deny"
): Promise<CommunityReportItem> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/community/reports/${reportId}/validate`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify({ vote }),
    })
  );
}

export async function verifyCommunityReport(
  accessToken: string,
  reportId: string,
  payload: {
    verification_status: "responder_verified" | "rejected";
    expected_version: number;
    notes: string;
  }
): Promise<CommunityReportItem> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/community/reports/${reportId}/verify`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    })
  );
}

export async function fetchCitizenWarnings(
  accessToken: string,
  districtCode: string
): Promise<{ district_code: string; items: CitizenWarningItem[] }> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/community/districts/${districtCode}/warnings`, {
      headers: authHeaders(accessToken),
    })
  );
}

export async function fetchAgentStatus(accessToken: string): Promise<AgentStatusResponse> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/agent/status`, { headers: authHeaders(accessToken) })
  );
}

export async function listAgentConversations(accessToken: string): Promise<ConversationSummary[]> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/agent/conversations`, { headers: authHeaders(accessToken) })
  );
}

export async function createAgentConversation(
  accessToken: string,
  districtCode: string,
  title: string
): Promise<ConversationSummary> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/agent/conversations`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify({ district_code: districtCode, title }),
    })
  );
}

export async function getAgentConversation(
  accessToken: string,
  conversationId: string
): Promise<ConversationDetail> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/agent/conversations/${conversationId}`, {
      headers: authHeaders(accessToken),
    })
  );
}

export async function sendAgentMessage(
  accessToken: string,
  conversationId: string,
  content: string,
  language: "en" | "hi" | "bn" = "en"
): Promise<{
  conversation_id: string;
  user_message: AgentMessageItem;
  assistant_message: AgentMessageItem;
}> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/agent/conversations/${conversationId}/messages`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify({ content, language }),
    })
  );
}


// ─── Visual Emergency Intelligence (Snap. Detect. Assess. Respond.) ──────────

export type VisualIncidentCategory =
  | "snow_blocked_road"
  | "landslide_rockfall"
  | "avalanche_debris"
  | "damaged_bridge_infrastructure"
  | "flooding"
  | "fire_smoke"
  | "damaged_water_infrastructure"
  | "other_unknown";

export type PriorityLevel = "P0" | "P1" | "P2" | "P3";

export interface VisionStatusResponse {
  provider: string;
  status: "configured" | "unconfigured";
  model_name: string;
  model_version: string;
  abstention_threshold: number;
  taxonomy: VisualIncidentCategory[];
  criticality_weights: Record<string, number>;
  provisional_notice: string;
  readiness_note: string;
}

export interface VisionClassificationResult {
  inference_status: "completed" | "abstained" | "unconfigured" | "failed";
  predicted_category: VisualIncidentCategory;
  confidence: number;
  secondary_categories: Array<{ category: VisualIncidentCategory; confidence: number }>;
  visual_evidence: string[];
  model_name: string;
  model_version: string;
  inferred_at: string;
  abstained: boolean;
  uncertainty_reason: string | null;
  is_validated_himalayan_classifier: boolean;
}

export interface AffectedSettlementSummary {
  settlement_code: string;
  settlement_name: string;
  valley: string;
  impact_type: "isolated_from_depots" | "detour_increased" | "corridor_adjacent";
  baseline_depot_km: number | null;
  disrupted_depot_km: number | null;
  verified_population: number | null;
  verified_vulnerable_population: number | null;
  min_days_of_supply: number | null;
}

export interface GeospatialConsequenceAssessment {
  nearest_road_segment_code: string | null;
  nearest_road_segment_name: string | null;
  nearest_road_highway_ref: string | null;
  distance_to_road_m: number | null;
  within_road_corridor: boolean;
  nearest_pass_code: string | null;
  nearest_pass_name: string | null;
  distance_to_pass_m: number | null;
  nearest_settlement_code: string | null;
  nearest_settlement_name: string | null;
  distance_to_settlement_m: number | null;
  is_bridge_corridor: boolean;
  alternative_route_available: boolean | null;
  newly_isolated_settlements: string[];
  affected_settlements: AffectedSettlementSummary[];
  nearest_reachable_depot_code: string | null;
  nearest_reachable_depot_name: string | null;
  nearest_depot_distance_km: number | null;
  weather_context: Record<string, unknown>;
  total_verified_population_exposed: number | null;
  total_verified_vulnerable_exposed: number | null;
  missing_inputs: string[];
  data_limitations: string[];
}

export interface CriticalityFactorScore {
  factor: string;
  weight: number;
  raw_score: number;
  weighted_contribution: number;
  data_available: boolean;
  explanation: string;
}

export interface CriticalityAssessment {
  methodology_version: string;
  score: number;
  priority_level: PriorityLevel;
  priority_label: string;
  confidence: number;
  insufficient_data: boolean;
  provisional_decision_support: boolean;
  clinically_validated: boolean;
  advisory_notice: string;
  factors: CriticalityFactorScore[];
  missing_inputs: string[];
  assumptions: string[];
}

export interface VisualReportItem {
  id: string;
  cluster_id: string;
  district_code: string;
  settlement_code: string | null;
  reporter_user_id: string;
  idempotency_key: string;
  latitude: number;
  longitude: number;
  gps_accuracy_m: number | null;
  gps_permission_granted: boolean;
  captured_at: string;
  citizen_description: string | null;
  citizen_category: VisualIncidentCategory | null;
  image_url: string;
  image_sha256: string;
  image_dhash: string;
  image_width: number;
  image_height: number;
  image_size_bytes: number;
  retention_expires_at: string;
  classification: VisionClassificationResult;
  is_probable_duplicate: boolean;
  duplicate_reason: string | null;
  duplicate_of_report_id: string | null;
  geospatial_assessment: GeospatialConsequenceAssessment;
  criticality: CriticalityAssessment;
  verification_status: "unverified" | "community_corroborated" | "responder_verified" | "rejected";
  verified_category: VisualIncidentCategory | null;
  provenance: DataProvenance;
  verified_by_user_id: string | null;
  verified_at: string | null;
  verification_notes: string | null;
  version: number;
  created_at: string;
  updated_at: string;
  idempotent_replay: boolean;
}

export interface VisualClusterItem {
  id: string;
  district_code: string;
  centroid_lat: number;
  centroid_lon: number;
  primary_category: VisualIncidentCategory;
  verification_status: "unverified" | "community_corroborated" | "responder_verified" | "rejected";
  provenance: DataProvenance;
  report_count: number;
  independent_corroboration_count: number;
  duplicate_count: number;
  max_criticality_score: number;
  priority_level: PriorityLevel;
  nearest_road_segment_code: string | null;
  affected_settlement_codes: string[];
  assigned_responder_id: string | null;
  linked_action_id: string | null;
  evolution_history: Array<{
    timestamp: string;
    event_type: string;
    summary: string;
    actor_role: string;
  }>;
  version: number;
  created_at: string;
  updated_at: string;
  reports: VisualReportItem[];
}

export async function fetchVisionStatus(accessToken: string): Promise<VisionStatusResponse> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/visual/status`, { headers: authHeaders(accessToken) })
  );
}

export async function submitVisualReport(
  accessToken: string,
  payload: {
    district_code: string;
    latitude: number;
    longitude: number;
    gps_accuracy_m: number | null;
    gps_permission_granted: boolean;
    captured_at: string;
    citizen_description?: string | null;
    citizen_category?: VisualIncidentCategory | null;
    settlement_code?: string | null;
  },
  imageBlob: Blob,
  idempotencyKey: string
): Promise<VisualReportItem> {
  const form = new FormData();
  form.append("image", imageBlob, "incident.jpg");
  form.append("district_code", payload.district_code);
  form.append("latitude", String(payload.latitude));
  form.append("longitude", String(payload.longitude));
  if (payload.gps_accuracy_m !== null) {
    form.append("gps_accuracy_m", String(payload.gps_accuracy_m));
  }
  form.append("gps_permission_granted", String(payload.gps_permission_granted));
  form.append("captured_at", payload.captured_at);
  if (payload.citizen_description) {
    form.append("citizen_description", payload.citizen_description);
  }
  if (payload.citizen_category) {
    form.append("citizen_category", payload.citizen_category);
  }
  if (payload.settlement_code) {
    form.append("settlement_code", payload.settlement_code);
  }

  return parseResponse(
    await fetch(`${API_BASE_URL}/visual/reports`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Idempotency-Key": idempotencyKey }),
      body: form,
    })
  );
}

export async function listVisualClusters(
  accessToken: string,
  districtCode: string,
  mineOnly = false
): Promise<VisualClusterItem[]> {
  return parseResponse(
    await fetch(
      `${API_BASE_URL}/visual/districts/${districtCode}/clusters?mine_only=${mineOnly}`,
      { headers: authHeaders(accessToken) }
    )
  );
}

export async function fetchVisualReportImageObjectUrl(
  accessToken: string,
  reportId: string
): Promise<string> {
  const res = await fetch(`${API_BASE_URL}/visual/reports/${reportId}/image`, {
    headers: authHeaders(accessToken),
  });
  if (!res.ok) {
    throw new ApiClientError("image_fetch_failed", "Unable to load incident photo.", res.status);
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export async function verifyVisualReport(
  accessToken: string,
  reportId: string,
  payload: {
    verification_status: "responder_verified" | "rejected";
    verified_category?: VisualIncidentCategory;
    expected_version: number;
    notes?: string;
    create_operational_action?: boolean;
    action_title?: string;
  }
): Promise<VisualReportItem> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/visual/reports/${reportId}/verify`, {
      method: "POST",
      headers: authHeaders(accessToken, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    })
  );
}


// ─── Real Elevation DEM Grid (AWS Open Data Terrarium) ──────────────────────

export interface DemGridResponse {
  district_code: string;
  provenance: DataProvenance;
  source: string;
  dataset_url: string;
  zoom: number;
  rows: number;
  cols: number;
  bounds: {
    south: number;
    north: number;
    west: number;
    east: number;
  };
  min_elevation_m: number;
  max_elevation_m: number;
  sha256: string;
  fetched_at: string;
  elevations_m: number[];
}

export async function fetchDistrictDemGrid(districtCode: string): Promise<DemGridResponse> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/geo/districts/${districtCode}/dem-grid`)
  );
}
