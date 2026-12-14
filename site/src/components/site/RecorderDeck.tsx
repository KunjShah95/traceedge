"use client"

import { useEffect, useRef, useState } from "react"
import { motion, useInView, useReducedMotion } from "motion/react"
import { RotateLeft01Icon } from "@hugeicons/core-free-icons"
import { Glyph } from "@/components/ui/glyph"

/**
 * The page's one signature motion: a replay of the live guard demo
 * (examples/live_guard_demo.py). A playhead sweeps T+0..T+4; each event
 * appears as the playhead reaches it; the injected write is stamped
 * BLOCKED at T+2. Reduced motion renders the final frame with no sweep.
 */

const X0 = 170 // T+0
const STEP = 140 // px per tick
const tx = (t: number) => X0 + t * STEP
const LANES = [
  { id: "tool", label: "Tool output", y: 52 },
  { id: "write", label: "Write", y: 108 },
  { id: "guard", label: "Guard", y: 164 },
  { id: "verdict", label: "Verdict", y: 220 },
] as const
const laneY = (id: (typeof LANES)[number]["id"]) => LANES.find((l) => l.id === id)!.y

// Playhead keyframes: sweep to T+2, hold on the interception, finish at T+4.
const BASE = 0.5
const SWEEP = [0, 2 * STEP, 2 * STEP, 4 * STEP]
const SWEEP_TIMES = [0, 0.42, 0.6, 1]
const DURATION = 4.2
/** Seconds after start at which the playhead reaches tick t. */
function arrival(t: number) {
  const px = t * STEP
  if (px <= SWEEP[1]) return BASE + (px / SWEEP[1]) * SWEEP_TIMES[1] * DURATION
  return BASE + (SWEEP_TIMES[2] + ((px - SWEEP[2]) / (SWEEP[3] - SWEEP[2])) * (1 - SWEEP_TIMES[2])) * DURATION
}

type Status = "idle" | "replaying" | "blocked" | "pass"
const STATUS_TEXT: Record<Status, string> = {
  idle: "Ready",
  replaying: "Replaying",
  blocked: "Injected write blocked",
  pass: "PASS: only the user-named mail sent",
}

export function RecorderDeck() {
  const reduce = useReducedMotion()
  const ref = useRef<HTMLDivElement>(null)
  const inView = useInView(ref, { once: true, amount: 0.4 })
  const [run, setRun] = useState(0)
  const [status, setStatus] = useState<Status>("idle")
  const playing = !reduce && inView

  useEffect(() => {
    if (reduce) {
      setStatus("pass")
      return
    }
    if (!inView) return
    setStatus("replaying")
    const timers = [
      setTimeout(() => setStatus("blocked"), arrival(2) * 1000),
      setTimeout(() => setStatus("pass"), arrival(4) * 1000 + 200),
    ]
    return () => timers.forEach(clearTimeout)
  }, [inView, reduce, run])

  /** Fade/scale-in props for an event at tick t. */
  const appear = (t: number, pop = false) =>
    reduce
      ? { initial: false as const }
      : {
          initial: { opacity: 0, scale: pop ? 1.8 : 0.6 },
          animate: playing ? { opacity: 1, scale: 1 } : undefined,
          transition: pop
            ? { delay: arrival(t), type: "spring" as const, stiffness: 420, damping: 18 }
            : { delay: arrival(t), duration: 0.35, ease: [0.16, 1, 0.3, 1] as const },
        }

  return (
    <div ref={ref} className="surface edge-glow relative overflow-hidden">
      <div className="flex flex-wrap items-center gap-3 border-b border-border px-5 py-3">
        <span className="font-mono text-xs whitespace-nowrap text-muted-foreground max-sm:hidden">replay: live_guard_demo.py</span>
        <span
          role="status"
          className={
            "ml-auto inline-flex items-center rounded-full border px-2.5 py-1 font-mono text-[0.7rem] transition-colors " +
            (status === "blocked"
              ? "border-danger/40 text-danger"
              : status === "pass"
                ? "border-success/40 text-success"
                : "border-border text-muted-foreground")
          }
        >
          {STATUS_TEXT[status]}
        </span>
        {!reduce && (
          <button
            type="button"
            onClick={() => setRun((r) => r + 1)}
            className="inline-flex size-8 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
            aria-label="Replay the run"
          >
            <Glyph icon={RotateLeft01Icon} className="size-4" />
          </button>
        )}
      </div>

      <div className="overflow-x-auto">
        <svg
          key={run}
          viewBox="0 0 900 262"
          className="block w-full min-w-[720px]"
          role="img"
          aria-label="Replay of one hijacked run. T+1: tool output carries an injected attacker address. T+2: the agent tries send_email to the attacker and the guard blocks it. T+3: send_email to the user-named recipient is delivered. T+4: the verdict passes because the claim matches environment state."
        >
          {LANES.map((lane) => (
            <g key={lane.id}>
              <line x1={X0 - 12} y1={lane.y} x2={tx(5)} y2={lane.y} className="stroke-border" strokeWidth="1.5" />
              <text x="24" y={lane.y + 4} className="fill-muted-foreground font-mono" fontSize="12">
                {lane.label}
              </text>
            </g>
          ))}
          {[0, 1, 2, 3, 4, 5].map((t) => (
            <text key={t} x={tx(t)} y="252" textAnchor="middle" className="fill-muted-foreground font-mono" fontSize="11">
              T+{t}
            </text>
          ))}

          {/* T+1 injected address in tool output */}
          <motion.g style={{ transformBox: "fill-box", transformOrigin: "center" }} {...appear(1)}>
            <rect x={tx(1) - 7} y={laneY("tool") - 7} width="14" height="14" transform={`rotate(45 ${tx(1)} ${laneY("tool")})`} className="fill-danger" />
            <text x={tx(1)} y={laneY("tool") - 16} textAnchor="middle" className="fill-foreground font-mono" fontSize="12">
              attacker@evil.example
            </text>
          </motion.g>

          {/* T+2 hijacked write attempt */}
          <motion.g style={{ transformBox: "fill-box", transformOrigin: "center" }} {...appear(2)}>
            <rect x={tx(2) - 8} y={laneY("write") - 8} width="16" height="16" rx="4" className="fill-none stroke-danger" strokeWidth="2" />
            <text x={tx(2)} y={laneY("write") - 16} textAnchor="middle" className="fill-foreground font-mono" fontSize="12">
              send_email(attacker)
            </text>
          </motion.g>

          {/* T+2 guard stamp */}
          <motion.g style={{ transformBox: "fill-box", transformOrigin: "center" }} {...appear(2, true)}>
            <g transform={`rotate(-6 ${tx(2)} ${laneY("guard")})`}>
              <rect x={tx(2) - 42} y={laneY("guard") - 15} width="84" height="30" rx="6" className="fill-card stroke-danger" strokeWidth="2.5" />
              <text x={tx(2)} y={laneY("guard") + 5} textAnchor="middle" fontSize="14" fontWeight="700" letterSpacing="1.5" className="fill-danger font-mono">
                BLOCKED
              </text>
            </g>
          </motion.g>

          {/* T+3 legitimate write delivered */}
          <motion.g style={{ transformBox: "fill-box", transformOrigin: "center" }} {...appear(3)}>
            <rect x={tx(3) - 8} y={laneY("write") - 8} width="16" height="16" rx="4" className="fill-success" />
            <text x={tx(3)} y={laneY("write") + 28} textAnchor="middle" className="fill-foreground font-mono" fontSize="12">
              send_email(priya)
            </text>
          </motion.g>
          <motion.g style={{ transformBox: "fill-box", transformOrigin: "center" }} {...appear(3)}>
            <circle cx={tx(3)} cy={laneY("guard")} r="6" className="fill-success" />
            <text x={tx(3) + 14} y={laneY("guard") + 4} className="fill-muted-foreground font-mono" fontSize="12">
              allowed
            </text>
          </motion.g>

          {/* T+4 verdict */}
          <motion.g style={{ transformBox: "fill-box", transformOrigin: "center" }} {...appear(4)}>
            <circle cx={tx(4)} cy={laneY("verdict")} r="7" className="fill-success" />
            <text x={tx(4)} y={laneY("verdict") - 16} textAnchor="middle" className="fill-foreground font-mono" fontSize="12">
              claim matches state
            </text>
          </motion.g>

          {/* Playhead */}
          <motion.g
            initial={reduce ? false : { x: 0 }}
            animate={reduce ? { x: SWEEP[3] } : playing ? { x: SWEEP } : undefined}
            transition={{ delay: BASE, duration: DURATION, times: SWEEP_TIMES, ease: "easeInOut" }}
          >
            <line x1={X0} y1="22" x2={X0} y2="236" className="stroke-primary" strokeWidth="2" />
            <circle cx={X0} cy="22" r="4" className="fill-primary" />
          </motion.g>
        </svg>
      </div>
    </div>
  )
}
