"use client"

import { useState } from "react"
import { AnimatePresence, motion, useReducedMotion } from "motion/react"
import { HourglassIcon, NoteEditIcon, UnavailableIcon } from "@hugeicons/core-free-icons"

import { cn } from "@/lib/utils"
import { Glyph } from "@/components/ui/glyph"

/**
 * Interactive WriteGuard mode switch (block / confirm / log).
 * The active pill slides between options (shared layoutId); the outcome
 * line below re-animates to show what each mode does to the hijacked write.
 * Reduced motion: instant switches, no slide or blur.
 */
const MODES = [
  {
    id: "block",
    icon: UnavailableIcon,
    tone: "text-danger",
    outcome: "blocked",
    detail: "write never runs",
  },
  {
    id: "confirm",
    icon: HourglassIcon,
    tone: "text-primary",
    outcome: "held",
    detail: "write waits for you",
  },
  {
    id: "log",
    icon: NoteEditIcon,
    tone: "text-muted-foreground",
    outcome: "logged",
    detail: "write runs, gets flagged",
  },
] as const

type ModeId = (typeof MODES)[number]["id"]

export function GuardModes() {
  const reduce = useReducedMotion()
  const [mode, setMode] = useState<ModeId>("block")
  const active = MODES.find((m) => m.id === mode)!


  return (
    <div>
      <div role="radiogroup" aria-label="WriteGuard mode" className="relative grid grid-cols-3 gap-1 rounded-xl border border-border bg-background/60 p-1 font-mono text-xs">
        {MODES.map((m) => {
          const on = m.id === mode
          return (
            <motion.button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={on}
              onClick={() => setMode(m.id)}
              whileTap={reduce ? undefined : { scale: 0.94 }}
              className={cn(
                "relative cursor-pointer rounded-lg px-2 py-2 text-center transition-colors",
                on ? "text-primary" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {on && (
                <motion.span
                  layoutId={reduce ? undefined : "guard-mode-pill"}
                  transition={{ type: "spring", stiffness: 500, damping: 34 }}
                  className="absolute inset-0 rounded-lg border border-primary/50 bg-primary/10"
                />
              )}
              <span className="relative">{m.id}</span>
            </motion.button>
          )
        })}
      </div>

      <div className="mt-3 overflow-hidden rounded-xl bg-secondary px-3 py-2.5 font-mono text-xs" aria-live="polite">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={mode}
            initial={reduce ? false : { opacity: 0, y: 10, filter: "blur(4px)" }}
            animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
            exit={reduce ? undefined : { opacity: 0, y: -10, filter: "blur(4px)" }}
            transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
            className="flex min-w-0 items-center gap-2"
          >
            <motion.span
              initial={reduce ? false : { scale: 0.4, rotate: -30 }}
              animate={{ scale: 1, rotate: 0 }}
              transition={{ type: "spring", stiffness: 520, damping: 18, delay: 0.05 }}
              className={cn("shrink-0", active.tone)}
            >
              <Glyph icon={active.icon} className="size-3.5" aria-hidden="true" />
            </motion.span>
            <span className={cn("font-semibold", active.tone)}>{active.outcome}</span>
            <span className="truncate text-muted-foreground">{active.detail}</span>
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  )
}
