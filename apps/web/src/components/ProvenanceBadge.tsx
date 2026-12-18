import { PROVENANCE_META, type DataProvenance } from "@/lib/provenance";
import { cn } from "@/lib/utils";

interface ProvenanceBadgeProps {
  provenance: DataProvenance;
  className?: string;
}

export function ProvenanceBadge({ provenance, className }: ProvenanceBadgeProps) {
  const meta = PROVENANCE_META[provenance];
  return (
    <span
      title={meta.description}
      className={cn(
        "inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-xs font-medium tracking-tight",
        meta.badgeClass,
        className
      )}
    >
      {meta.label}
    </span>
  );
}
