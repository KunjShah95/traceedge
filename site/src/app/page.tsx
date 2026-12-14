import { Benchmarks } from "@/components/site/Benchmarks"
import { Evidence } from "@/components/site/Evidence"
import { Footer } from "@/components/site/Footer"
import { Guard } from "@/components/site/Guard"
import { Hero } from "@/components/site/Hero"
import { HonestyFaq } from "@/components/site/HonestyFaq"
import { HowItWorks } from "@/components/site/HowItWorks"
import { Install } from "@/components/site/Install"
import { Nav } from "@/components/site/Nav"
import { Stats } from "@/components/site/Stats"

/**
 * Home (Server Component). Client islands at the leaves: Nav menu,
 * RecorderDeck replay, Benchmarks tabs, FAQ accordion, counters, copy buttons.
 */
export default function HomePage() {
  return (
    <div className="min-h-[100dvh] bg-background text-foreground">
      <Nav />
      <main id="top">
        <Hero />
        <Stats />
        <Evidence />
        <HowItWorks />
        <Benchmarks />
        <Guard />
        <HonestyFaq />
        <Install />
      </main>
      <Footer />
    </div>
  )
}
