import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  Bot,
  FileText,
  Plus,
  Send,
  ShieldCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import { PrimaryButton, SecondaryButton } from "@/components/ui/Primitives";
import { VoiceMicButton } from "@/components/ui/VoiceMicButton";
import {
  ApiClientError,
  createAgentConversation,
  fetchAgentStatus,
  generateSituationBrief,
  getAgentConversation,
  listAgentConversations,
  sendAgentMessage,
  type AgentMessageItem,
  type AgentStatusResponse,
  type ConversationSummary,
  type SituationBriefResponse,
} from "@/lib/api";
import {
  isSpeechSynthesisSupported,
  normalizeAppLanguage,
  speakText,
  stopSpeaking,
} from "@/lib/voice";

interface AgentAssistantPanelProps {
  accessToken: string;
  districtCode: string;
  mode?: "citizen" | "responder" | "command";
}

export function AgentAssistantPanel({
  accessToken,
  districtCode,
  mode = "command",
}: AgentAssistantPanelProps) {
  const { t, i18n } = useTranslation();
  const [statusInfo, setStatusInfo] = useState<AgentStatusResponse | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AgentMessageItem[]>([]);
  const [prompt, setPrompt] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [speakingMsgId, setSpeakingMsgId] = useState<string | null>(null);
  const [brief, setBrief] = useState<SituationBriefResponse | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);

  const isCitizenMode = mode === "citizen";
  const isResponderMode = mode === "responder";
  const ttsSupported = isSpeechSynthesisSupported();

  useEffect(() => {
    return () => stopSpeaking();
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [st, convs] = await Promise.all([
          fetchAgentStatus(accessToken),
          listAgentConversations(accessToken),
        ]);
        if (cancelled) return;
        setStatusInfo(st);
        setConversations(convs);
        if (convs.length > 0) setActiveConvId(convs[0].id);
      } catch (err) {
        if (!cancelled) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load FROSTLINE AI status."
          );
        }
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [accessToken]);

  useEffect(() => {
    if (!activeConvId) {
      setMessages([]);
      return;
    }
    let cancelled = false;
    async function loadDetail() {
      try {
        const detail = await getAgentConversation(accessToken, activeConvId!);
        if (!cancelled) setMessages(detail.messages);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof ApiClientError ? err.message : "Unable to load conversation.");
        }
      }
    }
    void loadDetail();
    return () => {
      cancelled = true;
    };
  }, [accessToken, activeConvId]);

  async function handleNewConversation() {
    setError(null);
    try {
      const created = await createAgentConversation(
        accessToken,
        districtCode,
        isCitizenMode ? `Winter Help (${districtCode})` : `Intelligence Brief (${districtCode})`
      );
      setConversations((prev) => [created, ...prev]);
      setActiveConvId(created.id);
      setMessages([]);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not create session.");
    }
  }

  async function handleSend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!prompt.trim() || statusInfo?.status !== "configured") return;
    setSending(true);
    setError(null);
    try {
      let convId = activeConvId;
      if (!convId) {
        const created = await createAgentConversation(
          accessToken,
          districtCode,
          prompt.trim().slice(0, 60)
        );
        setConversations((prev) => [created, ...prev]);
        setActiveConvId(created.id);
        convId = created.id;
      }
      const lang = normalizeAppLanguage(i18n.language);
      const turn = await sendAgentMessage(accessToken, convId, prompt.trim(), lang);
      setMessages((prev) => [...prev, turn.user_message, turn.assistant_message]);
      setPrompt("");
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "FROSTLINE AI request failed."
      );
    } finally {
      setSending(false);
    }
  }

  async function handleGenerateBrief() {
    setBriefLoading(true);
    setError(null);
    try {
      const lang = normalizeAppLanguage(i18n.language);
      const res = await generateSituationBrief(accessToken, districtCode, {
        language: lang,
        preferBedrock: true,
      });
      setBrief(res);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Unable to generate situation brief."
      );
    } finally {
      setBriefLoading(false);
    }
  }

  function toggleSpeakMessage(msgId: string, content: string) {
    if (speakingMsgId === msgId) {
      stopSpeaking();
      setSpeakingMsgId(null);
      return;
    }
    setSpeakingMsgId(msgId);
    const ok = speakText(content, i18n.language, () => {
      setSpeakingMsgId((cur) => (cur === msgId ? null : cur));
    });
    if (!ok) setSpeakingMsgId(null);
  }

  const isConfigured = statusInfo?.status === "configured";

  return (
    <section
      className={`rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument sm:p-6 ${
        isCitizenMode ? "mx-auto max-w-3xl" : ""
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-canvas-border pb-4">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-sepal/35 bg-sepal-soft text-sepal-ink">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            {!isCitizenMode && (
              <p className="text-[11px] font-semibold text-sepal-ink">
                English · हिन्दी · বাংলা · Voice &amp; Text
              </p>
            )}
            <h2 className="mt-0.5 font-serif text-2xl font-medium tracking-tight text-ink-primary">
              {isCitizenMode ? t("chat.citizenTitle") : "District Helper"}
            </h2>
            {isCitizenMode && (
              <p className="mt-1 text-xs text-ink-secondary">{t("chat.citizenSubtitle")}</p>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {statusInfo && (
            <span
              className={`inline-flex min-h-[38px] items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${
                isConfigured
                  ? "border-signal-verifiedBorder bg-signal-verifiedBg text-signal-verified"
                  : "border-signal-amberBorder bg-signal-amberBg text-signal-amber"
              }`}
            >
              {isConfigured ? (
                <>
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Smart Chat Ready
                </>
              ) : (
                <>
                  <AlertTriangle className="h-3.5 w-3.5" />
                  {isCitizenMode ? t("chat.chatPausedBadge") : "Summary Mode Only"}
                </>
              )}
            </span>
          )}
          {!isCitizenMode && (
            <PrimaryButton
              type="button"
              disabled={briefLoading}
              onClick={() => void handleGenerateBrief()}
              className="min-h-[42px] px-4 text-xs"
            >
              <FileText className="h-4 w-4" />
              {briefLoading ? "Preparing Summary…" : "Quick District Summary"}
            </PrimaryButton>
          )}
          <SecondaryButton type="button" onClick={() => void handleNewConversation()}>
            <Plus className="h-4 w-4" />
            {isCitizenMode ? t("chat.newSession") : "New Chat"}
          </SecondaryButton>
        </div>
      </div>

      {statusInfo && !isConfigured && (
        <div
          role="status"
          className="mt-4 rounded-xl border border-signal-amberBorder bg-signal-amberBg p-4 text-xs text-signal-amber"
        >
          {isCitizenMode ? (
            <p className="font-medium leading-relaxed">{t("chat.citizenUnconfigured")}</p>
          ) : (
            <>
              <p className="font-semibold">
                Live smart chat is currently off (cloud AI not connected yet). You can still tap
                &ldquo;Quick District Summary&rdquo; above for an instant district report.
              </p>
            </>
          )}
        </div>
      )}

      {!isCitizenMode && brief && (
        <div
          aria-label="District Summary"
          className="mt-4 space-y-3 rounded-xl border border-canvas-border bg-canvas-ground p-4 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-canvas-border pb-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-ink-primary">District Summary</span>
              <span
                className={`rounded-full border px-2.5 py-0.5 text-[10px] font-semibold ${
                  brief.generation_mode === "bedrock_ai"
                    ? "border-signal-verifiedBorder bg-signal-verifiedBg text-signal-verified"
                    : "border-signal-amberBorder bg-signal-amberBg text-signal-amber"
                }`}
              >
                {brief.generation_mode === "bedrock_ai"
                  ? "Smart Summary"
                  : "Standard Summary (Works Offline)"}
              </span>
            </div>
            <span className="font-medium text-ink-muted">Officer Approval Needed</span>
          </div>

          <p className="leading-relaxed text-ink-primary">{brief.executive_summary}</p>

          <div className="grid gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-canvas-border bg-white p-3">
              <p className="text-[11px] font-semibold text-ink-muted">
                Confirmed Status &amp; Weather
              </p>
              <ul className="mt-1.5 space-y-1.5">
                {brief.facts_and_forecasts.map((item, idx) => (
                  <li key={`fact-${idx}`} className="flex items-start gap-2 text-ink-primary">
                    <ProvenanceBadge provenance={item.provenance} />
                    <span>{item.statement}</span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="rounded-lg border border-canvas-border bg-white p-3">
              <p className="text-[11px] font-semibold text-ink-muted">
                Estimated Risks &amp; Supplies
              </p>
              <ul className="mt-1.5 space-y-1.5">
                {brief.deterministic_estimates.map((item, idx) => (
                  <li key={`est-${idx}`} className="flex items-start gap-2 text-ink-primary">
                    <ProvenanceBadge provenance={item.provenance} />
                    <span>{item.statement}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {brief.missing_or_stale_data.length > 0 && (
            <p className="rounded-lg bg-canvas-rail px-3 py-2 text-[11px] text-ink-secondary">
              <strong>Missing or Old Info:</strong> {brief.missing_or_stale_data.join(" · ")}
            </p>
          )}

          <div className="rounded-lg border border-sepal/35 bg-sepal-soft/50 p-3">
            <p className="text-[11px] font-semibold text-sepal-ink">
              Suggested Actions (Officer Approval Needed)
            </p>
            <ul className="mt-1.5 list-disc space-y-1 pl-4 text-ink-primary">
              {brief.commander_recommendations.map((rec, idx) => (
                <li key={`rec-${idx}`}>{rec}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {conversations.length > 0 && (
        <div className="mt-4 flex flex-wrap gap-2">
          {conversations.slice(0, 5).map((conv) => (
            <button
              key={conv.id}
              type="button"
              onClick={() => setActiveConvId(conv.id)}
              className={`btn-press min-h-[38px] rounded-xl border px-3 text-xs font-semibold transition-colors ${
                conv.id === activeConvId
                  ? "border-sepal bg-sepal-soft text-sepal-ink"
                  : "border-canvas-border bg-white text-ink-secondary hover:bg-canvas-rail"
              }`}
            >
              {conv.title}
            </button>
          ))}
        </div>
      )}

      {!(isCitizenMode && !isConfigured && messages.length === 0) && (
      <div className="mt-4 max-h-96 space-y-3 overflow-y-auto rounded-xl border border-canvas-border bg-canvas-ground p-4">
        {messages.length === 0 ? (
          <p className="text-sm leading-relaxed text-ink-secondary">
            {isCitizenMode
              ? t("chat.citizenEmpty")
              : isResponderMode
                ? "Ask in English, Hindi, or Bengali about village road status, weather, or supplies, or tap Quick District Summary above."
                : "Ask in English, Hindi, or Bengali about village road status, weather, food/fuel stock, or storm tests. Every answer shows the data it used."}
          </p>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-xl border p-4 text-sm ${
                msg.role === "user"
                  ? "border-sepal/35 bg-sepal-soft/60"
                  : "border-canvas-border bg-white"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-secondary">
                  {msg.role}
                </span>
                <div className="flex items-center gap-2">
                  {msg.role === "assistant" && ttsSupported && (
                    <button
                      type="button"
                      onClick={() => toggleSpeakMessage(msg.id, msg.content)}
                      className="btn-press inline-flex min-h-[32px] items-center gap-1 rounded-lg border border-canvas-border bg-canvas-ground px-2 text-[11px] font-semibold text-ink-primary hover:bg-sepal-soft"
                    >
                      {speakingMsgId === msg.id ? (
                        <>
                          <VolumeX className="h-3.5 w-3.5 text-signal-critical" />
                          {t("voice.stopReading")}
                        </>
                      ) : (
                        <>
                          <Volume2 className="h-3.5 w-3.5 text-sepal-ink" />
                          {t("voice.listen")}
                        </>
                      )}
                    </button>
                  )}
                  {msg.role === "assistant" && <ProvenanceBadge provenance={msg.provenance} />}
                </div>
              </div>
              <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-ink-primary">
                {msg.content}
              </p>

              {!isCitizenMode && msg.evidence.length > 0 && (
                <div className="mt-3 space-y-2 border-t border-canvas-border pt-3">
                  <p className="text-[11px] font-semibold text-ink-secondary">Data Used</p>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {msg.evidence.map((ev, idx) => (
                      <div
                        key={`${msg.id}-ev-${idx}`}
                        className="rounded-lg border border-canvas-border bg-canvas-ground p-3 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono font-semibold text-sepal-ink">
                            {ev.tool_name}
                          </span>
                          <ProvenanceBadge provenance={ev.provenance} />
                        </div>
                        <p className="mt-1 text-ink-primary">{ev.summary}</p>
                        <p className="mt-1 truncate font-mono text-[11px] text-ink-muted">
                          {ev.source_ref}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ))
        )}
      </div>
      )}

      {error && (
        <p
          role="alert"
          className="mt-3 rounded-xl border border-signal-criticalBorder bg-signal-criticalBg px-3.5 py-2.5 text-xs font-semibold text-signal-critical"
        >
          {error}
        </p>
      )}

      <form onSubmit={handleSend} className="mt-4 space-y-2.5">
        {isConfigured && (
          <div className="flex flex-wrap gap-1.5">
            {(isCitizenMode
              ? [
                  "Which roads are open right now?",
                  "Are there any urgent alerts near me?",
                  "What should my family keep ready for heavy snow?",
                ]
              : [
                  "Which villages are at high risk today?",
                  "Which mountain roads are blocked?",
                  "Where are food and heating fuel running low?",
                ]
            ).map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => setPrompt(q)}
                className="btn-press rounded-full border border-canvas-border bg-canvas-ground px-3 py-1.5 text-xs font-medium text-ink-primary hover:bg-sepal-soft"
              >
                {q}
              </button>
            ))}
          </div>
        )}
        <div className="flex flex-col gap-2 sm:flex-row sm:items-start">
        <div className="flex flex-1 items-start gap-2">
          <input
            type="text"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            disabled={!isConfigured || sending}
            placeholder={
              isConfigured
                ? isCitizenMode
                  ? t("chat.citizenPlaceholder")
                  : "Ask a question in English, Hindi, or Bengali..."
                : isCitizenMode
                  ? t("chat.citizenPlaceholder")
                  : "Smart chat is off — tap Quick District Summary above instead"
            }
            aria-label="Ask a question"
            className="min-h-[46px] flex-1 rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary disabled:bg-canvas-rail disabled:text-ink-muted"
          />
          <VoiceMicButton
            disabled={!isConfigured || sending}
            onTranscript={(spoken) =>
              setPrompt((prev) => (prev.trim() ? `${prev.trim()} ${spoken}` : spoken))
            }
            className="min-h-[46px]"
          />
        </div>
        <PrimaryButton
          type="submit"
          disabled={!isConfigured || sending || !prompt.trim()}
          className="sm:shrink-0"
        >
          <Send className="h-4 w-4" />
          {isCitizenMode ? t("chat.send") : "Send"}
        </PrimaryButton>
        </div>
      </form>
    </section>
  );
}
