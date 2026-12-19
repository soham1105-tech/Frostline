import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AgentAssistantPanel } from "@/components/AgentAssistantPanel";

describe("FROSTLINE AI Assistant UI", () => {
  it("shows explicit unconfigured state without faking AI responses and supports deterministic Situation Brief fallback", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/agent/status")) {
          return new Response(
            JSON.stringify({
              status: "unconfigured",
              sdk: "strands-agents",
              aws_region: "ap-south-1",
              model_id: "anthropic.claude-3-5-sonnet-20241022-v2:0",
              credentials_present: false,
              reason: "AWS credentials not found in standard boto3 credential chain.",
              available_tools: [
                "get_village_status",
                "get_weather_risk",
                "get_resource_status",
                "rank_villages",
                "simulate_storm",
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.endsWith("/agent/conversations")) {
          return new Response(JSON.stringify([]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.endsWith("/agent/districts/IN-HP-LS/situation-brief")) {
          return new Response(
            JSON.stringify({
              district_code: "IN-HP-LS",
              generated_at: "2026-12-19T12:00:00Z",
              generation_mode: "deterministic_fallback",
              model_id: null,
              fallback_reason: "agent_unconfigured",
              executive_summary:
                "Deterministic Situation Brief (IN-HP-LS): Highest-risk settlement is Losar (72/100).",
              facts_and_forecasts: [
                {
                  category: "verified_fact",
                  provenance: "verified",
                  source_ref: "geo:passes:IN-HP-LS",
                  statement: "1/5 mountain passes officially closed (PASS-KUNZUM).",
                },
              ],
              deterministic_estimates: [
                {
                  category: "deterministic_estimate",
                  provenance: "estimated",
                  source_ref: "geospatial_risk:LS-LOSAR",
                  statement: "Losar composite risk 72/100.",
                },
              ],
              missing_or_stale_data: ["Open-Meteo forecast not yet synced for 9/9 settlements."],
              commander_recommendations: [
                "Verify suspected road blockages via Field Responders (human approval required).",
              ],
              evidence: [],
              guardrails_triggered: [],
              requires_human_approval: true,
              advisory_notice: "Human approval mandatory.",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response("{}", { status: 404 });
      })
    );

    render(<AgentAssistantPanel accessToken="test-token" districtCode="IN-HP-LS" />);

    expect(await screen.findByText(/Amazon Bedrock Unconfigured/i)).toBeInTheDocument();
    expect(
      screen.getByText(/AWS credentials not found in standard boto3 credential chain/i)
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /send/i })).toBeDisabled();

    // Even when Bedrock is unconfigured, deterministic Situation Brief fallback works honestly
    fireEvent.click(screen.getByRole("button", { name: /Situation Brief/i }));
    expect(await screen.findByText(/Deterministic Fallback \(agent_unconfigured\)/i)).toBeInTheDocument();
    expect(screen.getByText(/1\/5 mountain passes officially closed/i)).toBeInTheDocument();
    expect(screen.getByText(/Commander Recommendations \(Human Approval Mandatory\)/i)).toBeInTheDocument();

    vi.unstubAllGlobals();
  });

  it("renders evidence cards with explicit provenance badges when configured", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/agent/status")) {
          return new Response(
            JSON.stringify({
              status: "configured",
              sdk: "strands-agents",
              aws_region: "ap-south-1",
              model_id: "anthropic.claude-3-5-sonnet-20241022-v2:0",
              credentials_present: true,
              reason: null,
              available_tools: ["get_village_status", "rank_villages", "simulate_storm"],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.endsWith("/agent/conversations")) {
          return new Response(
            JSON.stringify([
              {
                id: "conv-1",
                district_code: "IN-HP-LS",
                title: "Lahaul-Spiti Readiness",
                created_at: "2026-12-17T04:00:00Z",
                updated_at: "2026-12-17T04:01:00Z",
              },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.endsWith("/agent/conversations/conv-1")) {
          return new Response(
            JSON.stringify({
              id: "conv-1",
              district_code: "IN-HP-LS",
              title: "Lahaul-Spiti Readiness",
              created_at: "2026-12-17T04:00:00Z",
              updated_at: "2026-12-17T04:01:00Z",
              messages: [
                {
                  id: "m1",
                  role: "assistant",
                  content: "Losar has elevated winter isolation risk based on deterministic scoring.",
                  evidence: [
                    {
                      tool_name: "simulate_storm",
                      provenance: "synthetic",
                      source_ref: "digital_twin:IN-HP-LS",
                      timestamp: "2026-12-17T04:00:30Z",
                      summary: "72h storm isolates LS-LOSAR when Kunzum Pass closes.",
                    },
                  ],
                  tool_calls: ["simulate_storm"],
                  model_id: "anthropic.claude-3-5-sonnet-20241022-v2:0",
                  status: "completed",
                  provenance: "synthetic",
                  created_at: "2026-12-17T04:00:30Z",
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response("{}", { status: 404 });
      })
    );

    render(<AgentAssistantPanel accessToken="test-token" districtCode="IN-HP-LS" />);

    expect(await screen.findByText(/Bedrock Ready/i)).toBeInTheDocument();
    expect(await screen.findByText(/Losar has elevated winter isolation risk/i)).toBeInTheDocument();
    expect(screen.getByText("simulate_storm")).toBeInTheDocument();
    expect(screen.getAllByText("Synthetic")).toHaveLength(2);

    vi.unstubAllGlobals();
  });
});
