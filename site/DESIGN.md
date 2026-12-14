# TraceEdge site: design system (v3, 2026-12-12)

Full redesign. Direction: Manu Arora / Aceternity restraint (one signature
motion, near-black canvas, one accent) checked against the design-taste
pre-flight. v2 (cream "Flight Recorder") is retired; its components are
backed up outside the repo, not in `src/`.

## Tokens (`src/app/globals.css`)

- Dark is the identity; light is a designed counterpart via `prefers-color-scheme`.
- Canvas `#09090b` / `#fafaf9`; cards `#111114` / `#ffffff`; hairlines white/black at 8%.
- One accent: signal teal `#2dd4bf` (dark) / `#0f766e` (light, AA on white), chosen for this
  product (trace/verification signal; distinct from danger and success). Orange is not a
  standing default for future surfaces. Chart shades are the same teal at 100/62/34%.
- Semantic only: `--danger` (BLOCKED, forbidden), `--success` (delivered, PASS).
- Code panels use `--code-bg`, dark in both themes.
- Type: Satoshi (Fontshare, self-hosted in `src/app/fonts`, ITF FFL license alongside) for h1-h3;
  Geist for body; Geist Mono for numbers and code. All via `next/font`.
- Icons: Hugeicons free set only, through `components/ui/glyph.tsx` (stroke 1.8). No Lucide.
- Tabs: underline style, spring indicator, mono count badge, panels fade in.
- FAQ: one card per question; plus icon rotates to a close mark; open card border brightens.
- Shape lock: buttons and chips are pills, cards 20px, code panels 14px, bars 4px.

## Signature motion (the only one)

`RecorderDeck`: a replay of `examples/live_guard_demo.py`. The playhead sweeps
T+0 to T+4, events appear as it passes, the injected write gets a spring-stamped
BLOCKED, and a status pill steps through Replaying, blocked, PASS. There is a
replay button. Reduced motion renders the final frame. No other motion
exists: no scroll reveals, no count-ups, no beams, no moving borders.

## Rules

- **One-line text:** from `lg` up, every headline, lede, card title, card
  description and note fits on one line. Write short copy to fit; never
  rely on wrapping. Side-by-side card grids start at `xl` so card copy has
  room. FAQ answer bodies are the only paragraphs.
- No em or en dashes anywhere visible. Ranges use a hyphen (79-94%).
- Eyebrows: the hero pill only. No section numbering, no "CH-01" labels.
- Bars have no background tracks; the value sits at the bar end.
- One CTA label per intent: "Install the SDK" (nav and hero), and the
  Install section's terminal is the destination.
- Every number traces to `src/data/site.ts`, which traces to `benchmark/results/*.json`.
- Mobile: one column below `md`; the recorder deck scrolls inside its own frame.
