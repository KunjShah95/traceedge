import { Container } from "@/components/site/Section"
import { STATS } from "@/data/site"

/** Four headline numbers on hairline dividers. Static (no count-up): the deck is the only motion. */
export function Stats() {
  return (
    <section aria-label="Key results" className="border-y border-border">
      <Container>
        <dl className="grid grid-cols-1 divide-y divide-border sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x">
          {STATS.map((s, i) => (
            <div
              key={s.label}
              className={
                "flex flex-col gap-2 py-8 sm:px-6 lg:py-10 " +
                (i % 2 === 1 ? "sm:border-l sm:border-border lg:border-l-0 " : "") +
                (i < 2 ? "sm:border-b sm:border-border lg:border-b-0" : "")
              }
            >
              <dt className="order-2 text-sm leading-snug text-foreground">
                {s.label}
                <span className="mt-1 block text-muted-foreground">{s.sub}</span>
              </dt>
              <dd className={"order-1 font-mono text-4xl font-medium tracking-tight tabular-nums lg:text-[2.75rem] " + (i === 1 ? "text-primary" : "text-foreground")}>
                {s.value.toLocaleString("en-US", { minimumFractionDigits: s.decimals ?? 0, maximumFractionDigits: s.decimals ?? 0 })}
                {s.suffix}
              </dd>
            </div>
          ))}
        </dl>
      </Container>
    </section>
  )
}
