export const DATA_PROVENANCE_CLASSES = [
  "live",
  "verified",
  "estimated",
  "synthetic",
] as const;

export type DataProvenance = (typeof DATA_PROVENANCE_CLASSES)[number];

export function isValidProvenance(value: string): value is DataProvenance {
  return (DATA_PROVENANCE_CLASSES as readonly string[]).includes(value);
}

// WCAG 2.2 AA Light-Theme Badges (sunlight-readable, >= 4.5:1 contrast)
export const PROVENANCE_META: Record<
  DataProvenance,
  { label: string; description: string; badgeClass: string }
> = {
  live: {
    label: "Live",
    description: "Latest weather forecast update",
    badgeClass: "border-blue-300 bg-blue-50 text-blue-900",
  },
  verified: {
    label: "Confirmed",
    description: "Checked and confirmed by a local officer",
    badgeClass: "border-emerald-300 bg-emerald-50 text-emerald-900",
  },
  estimated: {
    label: "Estimate",
    description: "Calculated estimate or local report awaiting check",
    badgeClass: "border-amber-300 bg-amber-50 text-amber-950",
  },
  synthetic: {
    label: "Test Mode",
    description: "Practice storm test only — not real data",
    badgeClass: "border-dashed border-slate-400 bg-slate-100 text-slate-900",
  },
};
