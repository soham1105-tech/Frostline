/**
 * Real browser Web Speech API helpers (SpeechRecognition + SpeechSynthesis)
 * mapped to Indian BCP-47 locales (en-IN, hi-IN, bn-IN).
 * Never fakes transcripts or audio; degrades cleanly when unsupported or offline.
 */

export type FrostlineLanguage = "en" | "hi" | "bn";

export const SPEECH_LOCALE_BY_LANG: Record<FrostlineLanguage, string> = {
  en: "en-IN",
  hi: "hi-IN",
  bn: "bn-IN",
};

export function toSpeechLocale(lang: string | undefined): string {
  const normalized = (lang ?? "en").split("-")[0] as FrostlineLanguage;
  return SPEECH_LOCALE_BY_LANG[normalized] ?? "en-IN";
}

export function normalizeAppLanguage(lang: string | undefined): FrostlineLanguage {
  const base = (lang ?? "en").split("-")[0];
  if (base === "hi" || base === "bn") return base;
  return "en";
}

interface SpeechRecognitionResultAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  0: SpeechRecognitionResultAlternativeLike;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionErrorEventLike {
  error: string;
}

export interface SpeechRecognitionInstance {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
  onerror: ((ev: SpeechRecognitionErrorEventLike) => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionInstance;

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function isVoiceInputSupported(): boolean {
  return getSpeechRecognitionCtor() !== null;
}

export function isSpeechSynthesisSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.speechSynthesis !== "undefined" &&
    typeof SpeechSynthesisUtterance !== "undefined"
  );
}

export function createVoiceRecognizer(options: {
  language: string;
  onTranscript: (text: string, isFinal: boolean) => void;
  onStateChange: (listening: boolean) => void;
  onError: (code: string) => void;
}): SpeechRecognitionInstance | null {
  const Ctor = getSpeechRecognitionCtor();
  if (!Ctor) return null;

  const rec = new Ctor();
  rec.lang = toSpeechLocale(options.language);
  rec.continuous = false;
  rec.interimResults = true;
  rec.maxAlternatives = 1;

  rec.onstart = () => options.onStateChange(true);
  rec.onend = () => options.onStateChange(false);
  rec.onerror = (ev) => {
    options.onStateChange(false);
    options.onError(ev.error || "unknown");
  };
  rec.onresult = (ev) => {
    let combined = "";
    let hasFinal = false;
    for (let i = 0; i < ev.results.length; i++) {
      const item = ev.results[i];
      if (item && item[0]?.transcript) {
        combined += item[0].transcript;
        if (item.isFinal) hasFinal = true;
      }
    }
    if (combined.trim()) {
      options.onTranscript(combined.trim(), hasFinal);
    }
  };

  return rec;
}

export function speakText(
  text: string,
  language: string,
  onEnd?: () => void
): boolean {
  if (!isSpeechSynthesisSupported() || !text.trim()) return false;
  try {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    const locale = toSpeechLocale(language);
    utterance.lang = locale;
    utterance.rate = 0.96;

    const voices = window.speechSynthesis.getVoices();
    const match =
      voices.find((v) => v.lang.toLowerCase() === locale.toLowerCase()) ??
      voices.find((v) => v.lang.toLowerCase().startsWith(locale.slice(0, 2).toLowerCase()));
    if (match) utterance.voice = match;

    utterance.onend = () => onEnd?.();
    utterance.onerror = () => onEnd?.();
    window.speechSynthesis.speak(utterance);
    return true;
  } catch {
    onEnd?.();
    return false;
  }
}

export function stopSpeaking(): void {
  if (isSpeechSynthesisSupported()) {
    try {
      window.speechSynthesis.cancel();
    } catch {
      // ignore synthesis cancel errors
    }
  }
}
