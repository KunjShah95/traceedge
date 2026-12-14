import { cn } from "@/lib/utils"

/** TraceEdge mark: accent tile + evidence pulse line. Token-driven, so it follows the theme. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg className={cn("size-7", className)} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect x="2" y="2" width="28" height="28" rx="8" className="fill-primary" />
      <path
        d="M9 20.5 14 20.5 16.5 10 19 20.5 23 20.5"
        fill="none"
        className="stroke-primary-foreground"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}
