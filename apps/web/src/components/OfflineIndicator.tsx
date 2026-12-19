import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { CloudOff, Wifi, WifiOff } from "lucide-react";

import {
  countUnsyncedOutboxItems,
  subscribeOfflineStateChanged,
} from "@/lib/offlineOutbox";

export function OfflineIndicator() {
  const { t } = useTranslation();
  const [online, setOnline] = useState<boolean>(() =>
    typeof navigator === "undefined" ? true : navigator.onLine
  );
  const [unsyncedCount, setUnsyncedCount] = useState<number>(0);

  const refreshQueueCount = useCallback(async () => {
    try {
      const counts = await countUnsyncedOutboxItems();
      setUnsyncedCount(counts.totalUnsynced);
    } catch {
      // IndexedDB unavailable in restricted context
    }
  }, []);

  useEffect(() => {
    void refreshQueueCount();
    const handleOnline = () => setOnline(true);
    const handleOffline = () => setOnline(false);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    const unsub = subscribeOfflineStateChanged(() => void refreshQueueCount());
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
      unsub();
    };
  }, [refreshQueueCount]);

  return (
    <div
      role="status"
      aria-live="polite"
      className={`inline-flex min-h-[36px] items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium sm:gap-1.5 sm:px-3 sm:text-xs ${
        online
          ? "border-emerald-300 bg-emerald-50 text-emerald-900"
          : "border-amber-300 bg-amber-50 text-amber-950"
      }`}
    >
      {online ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
      <span>{online ? t("app.online") : t("app.offline")}</span>
      {unsyncedCount > 0 && (
        <span
          title={`${unsyncedCount} report(s) stored locally awaiting server receipt`}
          className="ml-0.5 inline-flex items-center gap-0.5 rounded-full bg-amber-900/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-950"
        >
          <CloudOff className="h-2.5 w-2.5" />
          {unsyncedCount}
        </span>
      )}
    </div>
  );
}
