import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { setAppLanguage } from "@/i18n";
import { AgentAssistantPanel } from "@/components/AgentAssistantPanel";
import { VoiceMicButton } from "@/components/ui/VoiceMicButton";
import { normalizeAppLanguage, toSpeechLocale } from "@/lib/voice";

describe("Multilingual Voice Input & Citizen Help Chat", () => {
  beforeEach(async () => {
    await act(async () => {
      setAppLanguage("en");
    });
  });

  it("maps English, Hindi, and Bengali app codes to Indian BCP-47 speech locales", () => {
    expect(toSpeechLocale("en")).toBe("en-IN");
    expect(toSpeechLocale("hi")).toBe("hi-IN");
    expect(toSpeechLocale("bn")).toBe("bn-IN");
    expect(toSpeechLocale("hi-IN")).toBe("hi-IN");
    expect(normalizeAppLanguage("bn-IN")).toBe("bn");
    expect(normalizeAppLanguage("unknown")).toBe("en");
  });

  it("degrades VoiceMicButton cleanly when SpeechRecognition is unavailable", () => {
    render(<VoiceMicButton onTranscript={vi.fn()} />);
    const btn = screen.getByRole("button", { name: /speak/i });
    expect(btn).toBeDisabled();
  });

  it("renders Citizen Help Chat in Hindi with voice input control and honest unconfigured state", async () => {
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
              reason: "No AWS credentials configured.",
              available_tools: ["get_village_status"],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      })
    );

    await act(async () => {
      setAppLanguage("hi");
    });

    render(<AgentAssistantPanel accessToken="tok" districtCode="IN-HP-LS" mode="citizen" />);

    expect(screen.getByText("शीतकालीन सहायता चैट")).toBeInTheDocument();
    expect(await screen.findByText(/Amazon Bedrock जुड़ने तक बंद हैं/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /बोलें/i })).toBeInTheDocument();

    vi.unstubAllGlobals();
  });
});
