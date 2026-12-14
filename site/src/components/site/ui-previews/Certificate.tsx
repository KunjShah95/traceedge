import { CheckmarkBadge01Icon } from "@hugeicons/core-free-icons"
import { Glyph } from "@/components/ui/glyph"

/**
 * Product preview: the assurance certificate that gates a release.
 * Illustrative values; the real one is produced by `traceedge demo`.
 */
const CHECKS = [
  ["Regression tests", "128 / 128 pass"],
  ["Open incidents", "0"],
  ["WriteGuard policy", "strict"],
] as const

export function Certificate() {
  return (
    <div className="flex h-full flex-col rounded-[14px] border border-border bg-secondary p-4">
      <div className="flex items-center gap-2">
        <Glyph icon={CheckmarkBadge01Icon} className="size-4.5 text-success" aria-hidden="true" />
        <span className="text-sm font-medium">Release certified</span>
        <span className="ml-auto font-mono text-[0.65rem] text-muted-foreground">Illustrative</span>
      </div>
      <dl className="mt-4 flex flex-col gap-2 font-mono text-xs">
        {CHECKS.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-3">
            <dt className="text-muted-foreground">{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-auto border-t border-border pt-3 font-mono text-[0.7rem] text-muted-foreground">
        <span className="text-foreground">ed25519</span> 9f3a 71c0 … 4be2 c21e
      </div>
    </div>
  )
}
