import { Cancel01Icon, Tick02Icon } from "@hugeicons/core-free-icons"

import { cn } from "@/lib/utils"
import { Glyph } from "@/components/ui/glyph"

/**
 * Product preview: the run inspector. Agent claim on the left, environment
 * verdict on the right. Rows are illustrative, shaped like the τ²-bench
 * failure classes the benchmarks section measures.
 */
const RUNS = [
  { id: "r-2041", task: "Cancel booking HAT-118", claim: "Cancelled", verdict: "omitted", field: "booking.status", note: "still active" },
  { id: "r-2042", task: "Exchange keyboard for blue", claim: "Exchanged", verdict: "wrong", field: "order.item_id", note: "red variant shipped" },
  { id: "r-2043", task: "Change flight to Friday", claim: "Changed", verdict: "forbidden", field: "payment.charges", note: "extra fee billed" },
  { id: "r-2044", task: "Email summary to Priya", claim: "Sent", verdict: "verified", field: "mail.to", note: "matches request" },
] as const

const VERDICT = {
  verified: "border-success/40 text-success",
  wrong: "border-primary/40 text-primary",
  forbidden: "border-danger/40 text-danger",
  omitted: "border-border-strong text-muted-foreground",
} as const

export function RunInspector() {
  return (
    <div className="surface edge-glow relative overflow-hidden">
      <div className="flex items-center gap-3 border-b border-border px-5 py-3">
        <span className="text-sm font-medium">Run inspector</span>
        <span className="rounded-full bg-secondary px-2 py-0.5 font-mono text-[0.7rem] text-muted-foreground">4 runs</span>
        <span className="ml-auto font-mono text-[0.7rem] text-muted-foreground">Illustrative</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-left text-sm">
          <thead>
            <tr className="border-b border-border font-mono text-[0.7rem] text-muted-foreground">
              <th className="px-5 py-2.5 font-normal">Run</th>
              <th className="px-3 py-2.5 font-normal">Task</th>
              <th className="px-3 py-2.5 font-normal">Agent said</th>
              <th className="px-3 py-2.5 font-normal">Environment</th>
              <th className="px-5 py-2.5 font-normal">Changed field</th>
            </tr>
          </thead>
          <tbody>
            {RUNS.map((r) => (
              <tr key={r.id} className="border-b border-border last:border-0 hover:bg-secondary/60">
                <td className="px-5 py-3.5 font-mono text-xs text-muted-foreground">{r.id}</td>
                <td className="px-3 py-3.5">{r.task}</td>
                <td className="px-3 py-3.5">
                  <span className="inline-flex items-center gap-1.5 text-muted-foreground">
                    <Glyph icon={Tick02Icon} className="size-3.5 text-success" aria-hidden="true" />
                    {r.claim}
                  </span>
                </td>
                <td className="px-3 py-3.5">
                  <span className={cn("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-xs", VERDICT[r.verdict])}>
                    {r.verdict === "verified" ? <Glyph icon={Tick02Icon} className="size-3" aria-hidden="true" /> : <Glyph icon={Cancel01Icon} className="size-3" aria-hidden="true" />}
                    {r.verdict}
                  </span>
                </td>
                <td className="px-5 py-3.5 font-mono text-xs">
                  {r.field}
                  <span className="ml-2 text-muted-foreground">{r.note}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
