import { Building2, HeartPulse, Landmark, Users } from "lucide-react";

import { cn } from "@/lib/utils";
import { INDUSTRIES, type Industry } from "@/types/common";

const INDUSTRY_META: Record<
  Industry,
  { label: string; icon: typeof HeartPulse }
> = {
  healthcare: { label: "Healthcare", icon: HeartPulse },
  hr: { label: "HR", icon: Users },
  financial: { label: "Financial", icon: Landmark },
  enterprise: { label: "Enterprise", icon: Building2 },
};

interface IndustrySelectorProps {
  value: Industry;
  onChange: (industry: Industry) => void;
}

// Selects the policy pack/vertical (`ChatRequest.category`) evaluated
// against every request — a segmented control, not a dropdown, since
// there are only four fixed verticals and this choice is central to the
// request, not an incidental setting.
export function IndustrySelector({ value, onChange }: IndustrySelectorProps) {
  return (
    <div>
      <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Policy vertical
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {INDUSTRIES.map((industry) => {
          const meta = INDUSTRY_META[industry];
          const isSelected = value === industry;
          return (
            <button
              key={industry}
              type="button"
              onClick={() => onChange(industry)}
              aria-pressed={isSelected}
              className={cn(
                "flex items-center gap-2 rounded-md border px-3 py-2.5 text-sm font-medium transition-colors",
                isSelected
                  ? "border-primary bg-primary text-primary-foreground"
                  : "border-border bg-card text-foreground hover:bg-secondary",
              )}
            >
              <meta.icon className="h-4 w-4" strokeWidth={1.75} />
              {meta.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}
