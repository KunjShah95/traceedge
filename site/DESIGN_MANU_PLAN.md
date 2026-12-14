# Manu Arora-style upgrade plan (applied to the warm TraceEdge site)

> Superseded by `DESIGN.md` (v3, dark identity). Kept for history; its warm/orange
> translation below no longer applies. Accent is now signal teal, chosen for this
> product; orange is not a standing default.

Audit date: 2026-12-12. Method: Manu Arora / Aceternity design taste
(copy great work deliberately, one signature motion per surface, restraint
around it, build in code, ship one polished component at a time).

## Codebase audit (what exists today)

| Asset | State |
|---|---|
| `site/` Next.js app | App Router, shadcn (base-nova) + Vengeance (StatsCounter, PopButton, AnimatedNumber/Button), warm token theme, 11 section components + `data/site.ts` |
| `website/` static v1 | Vanilla HTML/CSS/JS fallback, superseded by `site/` |
| `src/traceedge/dashboard.py` | Read-only HTML report + `traceedge serve` (product UI, not marketing) |
| Paper assets | `docs/paper/ieee/figures/*.pdf` (6 figs incl. transfer heatmap), `main.pdf` |
| Data | `benchmark/results/*.json` (all site numbers traced in `src/data/site.ts`) |

## Translation rules (Manu system → this site)

| Manu default | Here (user brief wins) |
|---|---|
| Near-black canvas | Warm cream canvas `#FFF6E9` (explicit warm/light brief) |
| Cyan/violet accent | Single orange→amber accent family, locked everywhere |
| Glow depth on dark | Warm radial glows + tinted shadows on light |
| Dot/line grid hero texture | Same, warm dots with radial mask (kept) |
| Inter/Geist display | Bricolage Grotesque display, Schibsted body, JetBrains Mono numbers |

## Signature components to build (`src/components/fx/`)

1. **SpotlightCard** — cursor-tracking radial glow (`--mx/--my` vars), warm amber.
   Used on: Evidence panels, How-it-works steps, Guard demo card.
2. **MovingBorder** — rotating conic-gradient border (Aceternity signature).
   Used on: hero terminal card only (one loud idea per surface).
3. **BackgroundBeams + dot grid** — drifting warm gradient lines + masked dot
   texture behind the hero. Transform-only animation.
4. **TextGenerate** — word-by-word blur reveal for the hero lede.
5. **TracingBeam** — scroll-progress gradient rail beside the 5 steps
   (Framer `useScroll` → scaleY), desktop only.

Restraint rules: no other new motion; existing CSS reveals stay; every fx
component honours `prefers-reduced-motion` (static/no-op) and works
copy-pasted alone (typed props, sensible defaults, `cn()` only).

## Order of work

1. fx primitives (this order = hero moment first: beams + moving border + text-generate)
2. Integrate Hero → Evidence/Guard (spotlight) → HowItWorks (tracing beam + spotlight)
3. Build, screenshot desktop+mobile, fix defects in one batch, stop.
