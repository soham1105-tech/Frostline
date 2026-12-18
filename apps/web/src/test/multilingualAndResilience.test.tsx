import "fake-indexeddb/auto";
import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import i18n, { setAppLanguage } from "@/i18n";
import { LanguageSwitcher } from "@/components/LanguageSwitcher";
import {
  enqueueOfflineReport,
  getOfflineDb,
  listOutboxItems,
  recoverInterruptedOutboxItems,
  resetOfflineDbForTests,
  syncOutbox,
} from "@/lib/offlineOutbox";

describe("Multilingual EN/HI/BN & Extended Offline Resilience", () => {
  beforeEach(async () => {
    resetOfflineDbForTests();
    const db = await getOfflineDb();
    await db.clear("outbox");
    await db.clear("cache");
    await act(async () => {
      setAppLanguage("en");
    });
  });

  it("switches cleanly between English, Hindi, and Bengali and updates document lang", async () => {
    render(<LanguageSwitcher />);

    expect(i18n.t("citizen.requestHelp")).toBe("Request Emergency Help");
    expect(document.documentElement.lang).toBe("en");

    await act(async () => {
      setAppLanguage("hi");
    });
    expect(document.documentElement.lang).toBe("hi");
    expect(i18n.t("citizen.requestHelp")).toBe("आपातकालीन सहायता मांगें");
    expect(i18n.t("citizen.reportProblem")).toBe("बंद सड़क या कमी रिपोर्ट करें");

    await act(async () => {
      setAppLanguage("bn");
    });
    expect(document.documentElement.lang).toBe("bn");
    expect(i18n.t("citizen.requestHelp")).toBe("জরুরি সাহায্য চান");
    expect(i18n.t("citizen.reportProblem")).toBe("বন্ধ রাস্তা বা সংকট জানান");

    expect(screen.getByRole("combobox", { name: /language/i })).toBeInTheDocument();
  });

  it("survives extended offline outage, 503 failures, restart, and syncs idempotently on recovery", async () => {
    const first = await enqueueOfflineReport({
      district_code: "IN-HP-LS",
      settlement_code: "LS-LOSAR",
      category: "blocked_road",
      severity: "critical",
      title: "Avalanche slide near Kunzum",
      description: "Road completely cut off after blizzard.",
      latitude: 32.435,
      longitude: 77.752,
    });
    const second = await enqueueOfflineReport({
      district_code: "IN-HP-LS",
      settlement_code: "LS-KIBBER",
      category: "fuel_shortage",
      severity: "high",
      title: "Kerosene & firewood low",
      description: "Three households running critically low.",
      latitude: 32.332,
      longitude: 78.008,
    });

    // Simulate upstream 503 outage during unstable connectivity
    const outageSync = await syncOutbox(
      async () => ({ ok: false, status: 503, errorMessage: "Service temporarily unavailable" }),
      { forceRetry: true }
    );
    expect(outageSync.submitted).toBe(0);
    expect(outageSync.failed).toBe(2);

    // Simulate app restart recovery + successful reconnect with deduplicated idempotency keys
    await recoverInterruptedOutboxItems();
    const seenKeys = new Set<string>();
    const recoveredSync = await syncOutbox(
      async (_payload, key) => {
        seenKeys.add(key);
        return { ok: true, status: 201, reportId: `srv-${key}` };
      },
      { forceRetry: true }
    );
    expect(recoveredSync.submitted).toBe(2);
    expect(seenKeys.has(first.idempotencyKey)).toBe(true);
    expect(seenKeys.has(second.idempotencyKey)).toBe(true);

    const remaining = await listOutboxItems();
    expect(remaining.every((item) => item.status === "submitted")).toBe(true);
  });
});
