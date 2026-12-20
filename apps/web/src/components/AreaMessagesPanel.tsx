import { useCallback, useEffect, useState, type FormEvent } from "react";
import { MessageCircle, Send } from "lucide-react";
import { PrimaryButton } from "@/components/ui/Primitives";
import {
  ApiClientError,
  fetchDistrictCitizens,
  listAreaMessages,
  sendAreaMessage,
  type AreaMessageItem,
  type DistrictCitizenSummary,
} from "@/lib/api";

interface AreaMessagesPanelProps {
  accessToken: string;
  districtCode: string;
  currentUserId: string;
  mode: "citizen" | "officer";
  villages: Array<{ code: string; name: string }>;
  liveTick?: number;
  preselectedCitizenId?: string | null;
}

function friendlySenderRole(role: string): string {
  switch (role) {
    case "commander":
      return "District Officer";
    case "field_responder":
      return "Field Officer";
    case "admin":
      return "District Control Room";
    default:
      return "Citizen";
  }
}

export function AreaMessagesPanel({
  accessToken,
  districtCode,
  currentUserId,
  mode,
  villages,
  liveTick = 0,
  preselectedCitizenId = null,
}: AreaMessagesPanelProps) {
  const [messages, setMessages] = useState<AreaMessageItem[]>([]);
  const [citizens, setCitizens] = useState<DistrictCitizenSummary[]>([]);
  const [selectedCitizenId, setSelectedCitizenId] = useState<string>("");
  const [selectedVillage, setSelectedVillage] = useState<string>("");
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    if (preselectedCitizenId) {
      setSelectedCitizenId(preselectedCitizenId);
    }
  }, [preselectedCitizenId]);

  const loadData = useCallback(async () => {
    try {
      const msgList = await listAreaMessages(accessToken, districtCode);
      setMessages(msgList);
      if (mode === "officer") {
        const citList = await fetchDistrictCitizens(accessToken, districtCode);
        setCitizens(citList);
      }
    } catch {
      // Offline or transient network error — retain last loaded messages
    }
  }, [accessToken, districtCode, mode]);

  useEffect(() => {
    void loadData();
  }, [loadData, liveTick]);

  const villageNameByCode = new Map(villages.map((v) => [v.code, v.name]));
  const citizenNameById = new Map(citizens.map((c) => [c.id, c.full_name]));

  async function handleSend(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setSending(true);
    setFeedback(null);
    try {
      const created = await sendAreaMessage(accessToken, {
        district_code: districtCode,
        settlement_code: selectedVillage || null,
        recipient_user_id: mode === "officer" && selectedCitizenId ? selectedCitizenId : null,
        message_text: text,
      });
      setMessages((prev) => [...prev, created]);
      setDraft("");
      setFeedback({
        kind: "ok",
        text:
          mode === "citizen"
            ? "Message sent to your district officers."
            : selectedCitizenId
              ? "Direct message sent to the citizen."
              : selectedVillage
                ? `Message sent to citizens in ${villageNameByCode.get(selectedVillage) ?? "this area"}.`
                : "Message sent to all citizens in this district.",
      });
    } catch (err) {
      setFeedback({
        kind: "err",
        text:
          err instanceof ApiClientError
            ? err.message
            : "Could not send message right now. Please try again.",
      });
    } finally {
      setSending(false);
    }
  }

  return (
    <section
      id="area-messages-panel"
      className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument"
    >
      <div className="border-b border-canvas-border pb-3.5">
        <div className="flex items-center gap-2">
          <MessageCircle className="h-5 w-5 text-sepal-ink" />
          <h2 className="text-base font-semibold text-ink-primary">
            {mode === "citizen" ? "Messages with Local Officers" : "Contact Citizens in Your Area"}
          </h2>
        </div>
        <p className="mt-0.5 text-xs text-ink-secondary">
          {mode === "citizen"
            ? "Read updates from District & Field Officers or send them a quick message."
            : "Send a direct message to one citizen or an update to a village or the whole district."}
        </p>
      </div>

      {/* Live message thread */}
      <div className="mt-4 max-h-72 space-y-2.5 overflow-y-auto pr-1">
        {messages.length === 0 ? (
          <p className="rounded-xl bg-canvas-ground px-4 py-4 text-xs text-ink-secondary">
            No messages yet.{" "}
            {mode === "citizen"
              ? "Write below if you need to reach your local officer."
              : "Write below to contact citizens in your area."}
          </p>
        ) : (
          messages.map((m) => {
            const isMine = m.sender_user_id === currentUserId;
            const targetLabel = m.recipient_user_id
              ? citizenNameById.get(m.recipient_user_id)
                ? `To ${citizenNameById.get(m.recipient_user_id)}`
                : "Direct message"
              : m.settlement_code
                ? `${villageNameByCode.get(m.settlement_code) ?? m.settlement_code} area`
                : m.sender_role === "citizen"
                  ? "To officers"
                  : "All citizens";
            return (
              <div
                key={m.id}
                className={`rounded-xl border px-3.5 py-2.5 text-xs ${
                  isMine
                    ? "ml-6 border-sepal-border bg-sepal-soft/60"
                    : "mr-6 border-canvas-border bg-canvas-ground"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <span className="font-semibold text-ink-primary">
                    {isMine ? "You" : m.sender_name}{" "}
                    <span className="font-normal text-ink-muted">
                      ({friendlySenderRole(m.sender_role)})
                    </span>
                  </span>
                  <span className="text-ink-muted">
                    {targetLabel} ·{" "}
                    {new Date(m.created_at).toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </span>
                </div>
                <p className="mt-1 whitespace-pre-line leading-relaxed text-ink-primary">
                  {m.message_text}
                </p>
              </div>
            );
          })
        )}
      </div>

      {/* Send form */}
      <form onSubmit={handleSend} className="mt-4 space-y-2.5 border-t border-canvas-border pt-4">
        <div className={`grid gap-2 ${mode === "officer" ? "sm:grid-cols-2" : ""}`}>
          {mode === "officer" && (
            <div>
              <label
                htmlFor="msg-recipient"
                className="block text-[11px] font-semibold text-ink-secondary"
              >
                Send to
              </label>
              <select
                id="msg-recipient"
                value={selectedCitizenId}
                onChange={(e) => setSelectedCitizenId(e.target.value)}
                className="mt-1 min-h-[42px] w-full rounded-xl border border-canvas-border bg-white px-3 text-xs text-ink-primary"
              >
                <option value="">All citizens in selected area</option>
                {citizens.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.full_name} ({c.email})
                  </option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label
              htmlFor="msg-village"
              className="block text-[11px] font-semibold text-ink-secondary"
            >
              Village / Area (optional)
            </label>
            <select
              id="msg-village"
              value={selectedVillage}
              onChange={(e) => setSelectedVillage(e.target.value)}
              className="mt-1 min-h-[42px] w-full rounded-xl border border-canvas-border bg-white px-3 text-xs text-ink-primary"
            >
              <option value="">Whole District (Lahaul-Spiti)</option>
              {villages.map((v) => (
                <option key={v.code} value={v.code}>
                  {v.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            type="text"
            required
            maxLength={1000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={
              mode === "citizen"
                ? "Type a message to your local officer..."
                : "Type an update or reply to citizens..."
            }
            className="min-h-[44px] flex-1 rounded-xl border border-canvas-border bg-white px-3.5 text-xs text-ink-primary"
          />
          <PrimaryButton type="submit" disabled={sending} className="min-h-[44px] px-4 text-xs">
            <Send className="h-3.5 w-3.5" />
            {sending ? "Sending..." : "Send"}
          </PrimaryButton>
        </div>

        {feedback && (
          <p
            role="status"
            className={`text-xs font-medium ${
              feedback.kind === "ok" ? "text-signal-verified" : "text-signal-critical"
            }`}
          >
            {feedback.text}
          </p>
        )}
      </form>
    </section>
  );
}
