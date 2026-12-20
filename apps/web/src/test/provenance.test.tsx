import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import { DATA_PROVENANCE_CLASSES, isValidProvenance } from "@/lib/provenance";

describe("Data Provenance Contract", () => {
  it("enforces exactly the four canonical data classes", () => {
    expect([...DATA_PROVENANCE_CLASSES]).toEqual([
      "live",
      "verified",
      "estimated",
      "synthetic",
    ]);
    expect(isValidProvenance("live")).toBe(true);
    expect(isValidProvenance("verified")).toBe(true);
    expect(isValidProvenance("estimated")).toBe(true);
    expect(isValidProvenance("synthetic")).toBe(true);
    expect(isValidProvenance("mock")).toBe(false);
  });

  it("renders distinct accessible badges for each provenance class", () => {
    const { rerender } = render(<ProvenanceBadge provenance="live" />);
    expect(screen.getByText("Live")).toBeInTheDocument();

    rerender(<ProvenanceBadge provenance="verified" />);
    expect(screen.getByText("Confirmed")).toBeInTheDocument();

    rerender(<ProvenanceBadge provenance="estimated" />);
    expect(screen.getByText("Estimate")).toBeInTheDocument();

    rerender(<ProvenanceBadge provenance="synthetic" />);
    expect(screen.getByText("Test Mode")).toBeInTheDocument();
  });
});
