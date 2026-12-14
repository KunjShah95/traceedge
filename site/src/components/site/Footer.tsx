import { BrandMark } from "@/components/site/BrandMark"
import { Container } from "@/components/site/Section"
import { PAPER_URL, REPO_URL } from "@/data/site"

const LINKS: Array<[string, string, boolean]> = [
  ["Evidence", "#evidence", false],
  ["Benchmarks", "#benchmarks", false],
  ["WriteGuard", "#guard", false],
  ["Paper", PAPER_URL, true],
  ["GitHub", REPO_URL, true],
]

/** Footer: brand line, links, and the data-provenance note. */
export function Footer() {
  return (
    <footer className="border-t border-border">
      <Container className="flex flex-col gap-6 py-12">
        <div className="flex flex-col gap-6 md:flex-row md:items-center md:justify-between">
          <p className="flex items-center gap-2.5 text-sm">
            <BrandMark className="size-6" />
            <span>
              <span className="font-semibold">TraceEdge</span>
              <span className="text-muted-foreground">: evidence-grounded reliability for AI agents</span>
            </span>
          </p>
          <nav className="flex flex-wrap gap-x-6 gap-y-2" aria-label="Footer">
            {LINKS.map(([label, href, external]) => (
              <a
                key={label}
                href={href}
                className="text-sm text-muted-foreground transition-colors hover:text-foreground"
                {...(external ? { target: "_blank", rel: "noreferrer" } : {})}
              >
                {label}
              </a>
            ))}
          </nav>
        </div>
        <p className="text-xs leading-relaxed text-muted-foreground">
          Every number traces to <code className="font-mono">benchmark/results/</code>. Replay results are upper bounds; detector audit P 1.00, R 0.94 (owner-labelled).
        </p>
      </Container>
      <div aria-hidden="true" className="pointer-events-none overflow-hidden select-none">
        <p className="text-fade mx-auto max-w-[1200px] translate-y-[18%] px-4 text-center text-[clamp(4rem,17vw,13rem)] leading-none font-semibold tracking-[-0.06em] opacity-[0.08]">
          TraceEdge
        </p>
      </div>
    </footer>
  )
}
