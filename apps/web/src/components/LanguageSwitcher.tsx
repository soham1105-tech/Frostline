import { useTranslation } from "react-i18next";
import { Globe } from "lucide-react";
import { SUPPORTED_LANGUAGES, setAppLanguage } from "@/i18n";

export function LanguageSwitcher() {
  const { i18n } = useTranslation();

  return (
    <label className="inline-flex min-h-[40px] items-center gap-1 rounded-full border border-canvas-border bg-white px-2.5 text-[11px] font-medium text-ink-primary sm:min-h-[44px] sm:gap-1.5 sm:px-3 sm:text-xs">
      <Globe className="h-3.5 w-3.5 text-sepal-ink" aria-hidden="true" />
      <span className="sr-only">Language</span>
      <select
        aria-label="Language"
        value={i18n.language}
        onChange={(e) => setAppLanguage(e.target.value)}
        className="bg-transparent text-xs font-medium text-ink-primary focus:outline-none"
      >
        {SUPPORTED_LANGUAGES.map((lang) => (
          <option key={lang.code} value={lang.code}>
            {lang.nativeLabel}
          </option>
        ))}
      </select>
    </label>
  );
}
