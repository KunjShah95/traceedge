# TraceEdge website (Next.js)

Dark-identity marketing site (light via `prefers-color-scheme`), built
section-by-section. Next.js App Router (`src/app`) with Server Components
composing client islands at the leaves (RecorderDeck replay, Benchmarks
tabs, FAQ accordion, copy buttons, interactive previews).

Design system of record: `DESIGN.md`. Accent is signal teal, chosen for
this product; there is no default brand hue (orange included).

## Develop

```powershell
cd site
npm install
npm run dev        # Next.js dev server (Turbopack)
npm run build      # production build -> .next/
npm run start      # serve the production build
```

## Stack

- Next.js 16 + React 19 + TypeScript, Tailwind CSS v4 (`@tailwindcss/postcss`)
- shadcn/ui (Base UI primitives): Button, Card, Badge, Tabs, Accordion, Separator in `src/components/ui/`
- Motion via `motion` (RecorderDeck signature replay; tabs/previews use small springs)
- Fonts: Satoshi (display, self-hosted) · Geist (body) · Geist Mono — via `next/font` in `src/app/layout.tsx`
- Icons: Hugeicons free set only, through `src/components/ui/glyph.tsx`

## Structure (one job per file)

| File | Owns |
|---|---|
| `src/data/site.ts` | Every number on the page + its artifact source |
| `src/components/site/BrandMark.tsx` | Logo mark |
| `src/components/site/CopyButton.tsx` | Copy-to-clipboard with feedback |
| `src/components/site/Section.tsx` | Container, section headers, primary/ghost pill links |
| `src/components/site/Nav.tsx` | Floating pill nav + single primary CTA intent |
| `src/components/site/Hero.tsx` | Value prop + CTAs, RecorderDeck as the hero asset |
| `src/components/site/RecorderDeck.tsx` | Signature motion: replay of the live guard demo |
| `src/components/site/Stats.tsx` | Four headline numbers |
| `src/components/site/Evidence.tsx` | False-success + failure-composition charts |
| `src/components/site/HowItWorks.tsx` | Bento loop: trace to verdict to regression test |
| `src/components/site/Benchmarks.tsx` | Tabs: failure types / honesty / transfer heatmap |
| `src/components/site/Guard.tsx` | WriteGuard operating points + confirm-mode preview |
| `src/components/site/HonestyFaq.tsx` | Honesty Index callout + evaluator FAQ accordion |
| `src/components/site/Install.tsx` | Quick-start commands + feature checklist |
| `src/components/site/Footer.tsx` | Footer + data-provenance note |
| `src/app/globals.css` | v3 token theme (dark identity, signal-teal accent) |

The previous vanilla static version remains in `../website/` as a fallback.
Paper link points at the GitHub-hosted PDF.
