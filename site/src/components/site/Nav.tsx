"use client"

import { useEffect, useState } from "react"
import { Cancel01Icon, Menu01Icon } from "@hugeicons/core-free-icons"
import { useMotionValueEvent, useScroll } from "motion/react"

import { BrandMark } from "@/components/site/BrandMark"
import { cn } from "@/lib/utils"
import { Glyph } from "@/components/ui/glyph"

const LINKS: Array<[string, string]> = [
  ["Evidence", "#evidence"],
  ["How it works", "#how"],
  ["Benchmarks", "#benchmarks"],
  ["WriteGuard", "#guard"],
  ["Honesty Index", "#honesty"],
]

/**
 * Floating pill nav (64px). Desktop: one line. Below lg: disclosure menu
 * that closes on link click and on Escape.
 */
export function Nav() {
  const [open, setOpen] = useState(false)
  const [scrolled, setScrolled] = useState(false)
  const { scrollY } = useScroll()
  // Discrete threshold only: re-renders twice per page, not per frame.
  useMotionValueEvent(scrollY, "change", (y) => setScrolled(y > 24))

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false)
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [open])

  return (
    <header className="sticky top-0 z-50 px-3 pt-3">
      <div
        className={cn(
          "mx-auto max-w-[1200px] rounded-full border transition-[background-color,border-color,box-shadow] duration-300",
          scrolled || open
            ? "border-border bg-background/75 shadow-[0_8px_32px_-12px_rgb(0_0_0/0.35)] backdrop-blur-xl supports-[not(backdrop-filter:blur(1px))]:bg-background"
            : "border-transparent bg-transparent",
        )}
      >
        <div className="flex h-14 items-center gap-4 pr-2 pl-4">
          <a href="#top" className="flex items-center gap-2 text-[0.95rem] font-semibold tracking-tight" aria-label="TraceEdge home">
            <BrandMark className="size-6" />
            TraceEdge
          </a>
          <nav className="ml-auto hidden items-center gap-1 lg:flex" aria-label="Primary">
            {LINKS.map(([label, href]) => (
              <a
                key={href}
                href={href}
                className="rounded-full px-3 py-1.5 text-sm text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
              >
                {label}
              </a>
            ))}
          </nav>
          <a
            href="#install"
            className="ml-auto inline-flex h-10 items-center rounded-full bg-primary px-4 text-sm font-medium whitespace-nowrap text-primary-foreground transition-colors hover:bg-primary/90 lg:ml-2"
          >
            Install the SDK
          </a>
          <button
            type="button"
            className="inline-flex size-10 items-center justify-center rounded-full text-muted-foreground hover:bg-secondary hover:text-foreground lg:hidden"
            aria-expanded={open}
            aria-controls="mobile-nav"
            aria-label={open ? "Close menu" : "Open menu"}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? <Glyph icon={Cancel01Icon} className="size-5" /> : <Glyph icon={Menu01Icon} className="size-5" />}
          </button>
        </div>
      </div>
      <nav
        id="mobile-nav"
        aria-label="Mobile"
        className={cn(
          "mx-auto mt-2 max-w-[1200px] rounded-3xl border border-border bg-card p-2 shadow-xl lg:hidden",
          open ? "block" : "hidden",
        )}
      >
        {LINKS.map(([label, href]) => (
          <a
            key={href}
            href={href}
            onClick={() => setOpen(false)}
            className="block rounded-2xl px-4 py-3 text-base text-foreground hover:bg-secondary"
          >
            {label}
          </a>
        ))}
      </nav>
    </header>
  )
}
