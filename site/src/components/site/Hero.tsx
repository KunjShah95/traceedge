import { ArrowRight02Icon, BookOpen01Icon } from "@hugeicons/core-free-icons"

import { Container, GhostLink, PrimaryLink } from "@/components/site/Section"
import { RecorderDeck } from "@/components/site/RecorderDeck"
import { PAPER_URL } from "@/data/site"
import { Glyph } from "@/components/ui/glyph"

/**
 * Hero: left-aligned value prop (eyebrow, 2-line headline, 18-word lede,
 * one primary + one secondary CTA), then the recorder deck as the asset.
 * Static dot grid + one soft accent glow behind; the deck carries all motion.
 */
export function Hero() {
  return (
    <section className="relative isolate overflow-hidden">
      <div aria-hidden="true" className="dot-grid absolute inset-0 -z-10" />
      <div
        aria-hidden="true"
        className="absolute top-[-20%] left-1/2 -z-10 h-[520px] w-[900px] -translate-x-1/2 rounded-full bg-[radial-gradient(closest-side,var(--glow),transparent)] blur-2xl"
      />
      <Container className="pt-16 pb-20 md:pt-24 md:pb-28">
        <p className="inline-flex items-center rounded-full border border-border px-3 py-1 text-xs text-muted-foreground">
          Evidence-grounded assurance for AI agents
        </p>
        <h1 className="mt-6 text-[clamp(2.6rem,6.2vw,4.75rem)] leading-[1.02] font-semibold tracking-[-0.035em]">
          <span className="text-fade block">The model reports.</span>
          <span className="text-accent-fade block">The environment decides.</span>
        </h1>
        <p className="mt-6 max-w-[46ch] text-lg lg:max-w-none lg:whitespace-nowrap leading-relaxed text-muted-foreground">
          Checks agent claims against real state, names the failed field, blocks hijacked writes.
        </p>
        <div className="mt-8 flex flex-wrap items-center gap-3">
          <PrimaryLink href="#install">
            Install the SDK
            <Glyph icon={ArrowRight02Icon} className="size-4" aria-hidden="true" />
          </PrimaryLink>
          <GhostLink href={PAPER_URL} external>
            <Glyph icon={BookOpen01Icon} className="size-4" aria-hidden="true" />
            Read the paper
          </GhostLink>
        </div>

        <div className="relative mt-14 md:mt-16">
          <div aria-hidden="true" className="absolute -inset-x-6 -inset-y-6 -z-10 rounded-[32px] bg-[radial-gradient(60%_50%_at_50%_0%,var(--glow),transparent)]" />
          <RecorderDeck />
        </div>
      </Container>
    </section>
  )
}
