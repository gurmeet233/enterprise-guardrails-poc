import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { toneClasses, type Tone } from "@/lib/format";

interface StatusBadgeProps {
  label: string;
  tone: Tone;
  className?: string;
}

// Composes the shadcn Badge with the dashboard's semantic tone system,
// rather than hand-editing components/ui/badge.tsx's variants.
export function StatusBadge({ label, tone, className }: StatusBadgeProps) {
  return (
    <Badge
      variant="outline"
      className={cn("font-medium capitalize", toneClasses(tone), className)}
    >
      {label}
    </Badge>
  );
}
