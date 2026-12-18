import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "@/i18n/locales/en.json";
import hi from "@/i18n/locales/hi.json";
import bn from "@/i18n/locales/bn.json";

export const SUPPORTED_LANGUAGES = [
  { code: "en", label: "English", nativeLabel: "English" },
  { code: "hi", label: "Hindi", nativeLabel: "हिन्दी" },
  { code: "bn", label: "Bengali", nativeLabel: "বাংলা" },
] as const;

const STORAGE_KEY = "frostline.lang.v1";

function detectInitialLanguage(): string {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved && SUPPORTED_LANGUAGES.some((l) => l.code === saved)) {
      return saved;
    }
  } catch {
    // ignore storage errors
  }
  return "en";
}

const initialLng = detectInitialLanguage();
if (typeof document !== "undefined") {
  document.documentElement.lang = initialLng;
}

void i18n.use(initReactI18next).init({
  resources: {
    en: { translation: en },
    hi: { translation: hi },
    bn: { translation: bn },
  },
  lng: initialLng,
  fallbackLng: "en",
  interpolation: { escapeValue: false },
});

export function setAppLanguage(code: string): void {
  void i18n.changeLanguage(code);
  if (typeof document !== "undefined") {
    document.documentElement.lang = code;
  }
  try {
    window.localStorage.setItem(STORAGE_KEY, code);
  } catch {
    // ignore storage errors
  }
}

export default i18n;
