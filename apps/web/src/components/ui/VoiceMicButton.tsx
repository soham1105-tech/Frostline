import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Mic, MicOff, Square } from "lucide-react";
import {
  createVoiceRecognizer,
  isVoiceInputSupported,
  toSpeechLocale,
  type SpeechRecognitionInstance,
} from "@/lib/voice";
import { cn } from "@/lib/utils";

interface VoiceMicButtonProps {
  onTranscript: (transcript: string) => void;
  disabled?: boolean;
  label?: string;
  className?: string;
  compact?: boolean;
}

export function VoiceMicButton({
  onTranscript,
  disabled = false,
  label,
  className,
  compact = false,
}: VoiceMicButtonProps) {
  const { t, i18n } = useTranslation();
  const supported = isVoiceInputSupported();
  const [listening, setListening] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const recRef = useRef<SpeechRecognitionInstance | null>(null);

  useEffect(() => {
    return () => {
      recRef.current?.abort();
      recRef.current = null;
    };
  }, []);

  function handleToggle() {
    setErrorMsg(null);
    if (listening && recRef.current) {
      recRef.current.stop();
      return;
    }
    if (!supported) {
      setErrorMsg(t("voice.unsupported"));
      return;
    }
    if (typeof navigator !== "undefined" && !navigator.onLine) {
      setErrorMsg(t("voice.offlineUnavailable"));
      return;
    }

    const rec = createVoiceRecognizer({
      language: i18n.language,
      onTranscript: (text, isFinal) => {
        if (isFinal) {
          onTranscript(text);
        }
      },
      onStateChange: (active) => setListening(active),
      onError: (code) => {
        if (code === "not-allowed" || code === "service-not-allowed") {
          setErrorMsg(t("voice.micDenied"));
        } else if (code === "network") {
          setErrorMsg(t("voice.offlineUnavailable"));
        } else if (code !== "aborted") {
          setErrorMsg(t("voice.noSpeech"));
        }
      },
    });

    if (!rec) {
      setErrorMsg(t("voice.unsupported"));
      return;
    }

    recRef.current = rec;
    try {
      rec.start();
    } catch {
      setListening(false);
      setErrorMsg(t("voice.unsupported"));
    }
  }

  const localeTag = toSpeechLocale(i18n.language);
  const accessibleLabel =
    label ?? (listening ? t("voice.stopListening") : `${t("voice.speak")} (${localeTag})`);

  return (
    <div className="inline-flex flex-col items-end gap-1">
      <button
        type="button"
        onClick={handleToggle}
        disabled={disabled || !supported}
        aria-pressed={listening}
        aria-label={accessibleLabel}
        title={
          supported
            ? `${t("voice.speak")} (${localeTag})`
            : t("voice.unsupported")
        }
        className={cn(
          "btn-press inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border px-3 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-45",
          listening
            ? "border-signal-critical bg-signal-criticalBg text-signal-critical ring-2 ring-signal-critical/25"
            : "border-canvas-border bg-white text-ink-primary hover:border-sepal-rule hover:bg-sepal-soft/60",
          className
        )}
      >
        {!supported ? (
          <MicOff className="h-4 w-4 text-ink-muted" />
        ) : listening ? (
          <Square className="h-3.5 w-3.5 fill-current" />
        ) : (
          <Mic className="h-4 w-4 text-sepal-ink" />
        )}
        {!compact && (
          <span>
            {listening ? t("voice.listening") : t("voice.speak")}
          </span>
        )}
      </button>
      {errorMsg && (
        <span role="status" className="text-[11px] font-medium text-signal-amber">
          {errorMsg}
        </span>
      )}
    </div>
  );
}
