import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { GeospatialIntelligencePanel } from "@/components/GeospatialIntelligencePanel";
import { OfflineIndicator } from "@/components/OfflineIndicator";

describe("Stage 10 Accessibility, Mobile Touch Targets & Offline State Clarity", () => {
  it("exposes WCAG 2.2 AA WAI-ARIA tablist semantics and >=44px touch targets on GeospatialIntelligencePanel", () => {
    render(
      <GeospatialIntelligencePanel
        accessToken="test-token"
        districtCode="IN-HP-LS"
        intelligence={null}
        evacuationPlan={null}
        loading={false}
        error={null}
        avoidSuspectedBlockages={false}
        onToggleAvoidSuspected={vi.fn()}
        showRiskHalos={true}
        onToggleRiskHalos={vi.fn()}
        onSelectSettlement={vi.fn()}
        onDraftCreated={vi.fn().mockResolvedValue(undefined)}
      />
    );

    const tablist = screen.getByRole("tablist", { name: /Geospatial Intelligence Views/i });
    expect(tablist).toBeInTheDocument();

    const tabs = screen.getAllByRole("tab");
    expect(tabs).toHaveLength(3);
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");
    expect(tabs[1]).toHaveAttribute("aria-selected", "false");

    for (const tab of tabs) {
      expect(tab.className).toContain("min-h-[44px]");
      expect(tab.className).toContain("focus-visible:outline");
    }

    fireEvent.click(tabs[1]);
    expect(tabs[0]).toHaveAttribute("aria-selected", "false");
    expect(tabs[1]).toHaveAttribute("aria-selected", "true");
  });

  it("clearly transitions OfflineIndicator to accessible offline status on network loss", async () => {
    render(<OfflineIndicator />);
    const statusBadge = screen.getByRole("status");
    expect(statusBadge).toHaveAttribute("aria-live", "polite");

    fireEvent(window, new Event("offline"));
    expect(statusBadge.className).toContain("amber");
  });
});
