import { render, screen } from "@testing-library/react";
import { AlertTriangle } from "lucide-react";
import { describe, expect, it } from "vitest";
import {
  DepletionBar,
  EmptyInstrumentState,
  PrimaryButton,
  SecondaryButton,
} from "@/components/ui/Primitives";

describe("Alpine Field Intelligence Design Primitives", () => {
  it("renders black primary button with accessible minimum height and white text", () => {
    render(<PrimaryButton>Dispatch Convoy</PrimaryButton>);
    const btn = screen.getByRole("button", { name: "Dispatch Convoy" });
    expect(btn.className).toContain("bg-[#0D0F0E]");
    expect(btn.className).toContain("text-white");
    expect(btn.className).toContain("min-h-[46px]");
  });

  it("renders secondary button with light surface and border", () => {
    render(<SecondaryButton>Cancel</SecondaryButton>);
    const btn = screen.getByRole("button", { name: "Cancel" });
    expect(btn.className).toContain("bg-white");
    expect(btn.className).toContain("min-h-[44px]");
  });

  it("renders survival DepletionBar with tabular days remaining and freeze risk badge", () => {
    render(
      <DepletionBar
        label="drinking_water"
        daysRemaining={3.5}
        status="warning"
        unitSummary="1200 L recorded · Verified"
        freezeRisk
      />
    );
    expect(screen.getByText(/drinking water/i)).toBeInTheDocument();
    expect(screen.getByText("3.5d")).toBeInTheDocument();
    expect(screen.getByText("Freeze Risk")).toBeInTheDocument();
  });

  it("renders honest missing-data state on DepletionBar when stock is absent", () => {
    render(
      <DepletionBar
        label="heating_fuel"
        daysRemaining={null}
        status="insufficient_data"
        unitSummary="No verified village stock recorded"
      />
    );
    expect(screen.getByText("No stock data")).toBeInTheDocument();
  });

  it("renders EmptyInstrumentState with plain guidance", () => {
    render(
      <EmptyInstrumentState
        icon={<AlertTriangle className="h-4 w-4" />}
        title="No alerts active"
        description="Run evaluation to check district thresholds."
      />
    );
    expect(screen.getByText("No alerts active")).toBeInTheDocument();
    expect(screen.getByText("Run evaluation to check district thresholds.")).toBeInTheDocument();
  });
});
