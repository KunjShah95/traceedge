# TraceEdge — IEEE manuscript

**Build:** `make_figures.py` regenerates `figures/*.pdf` from `benchmark/results/*.json`; then compile `main.tex` with any IEEEtran-capable engine (`tectonic main.tex`, or `pdflatex`+`bibtex`).

- `main.tex` / `refs.bib` — IEEEtran conference paper (6 pp. compiled 2026-12-11)
- `main.pdf` — compiled output
- `figures/` — architecture diagram + 5 data figures, all plotted from committed result JSONs (no hard-coded values)
- `make_figures.py` — `.venv\Scripts\python.exe docs/paper/ieee/make_figures.py`

**Before submission:** replace `[Author Name]` / `[Institution, City, Country, email]` placeholders; write the Acknowledgment AI-use disclosure per IEEE/venue policy; confirm page limit (ASE 2027 dates/effort remain unverified ⚠️ — see `../VENUES.md`).

**Snapshot note (2026-12-11):** the working tree's `real_runs.json` and claim detector were regenerated concurrently (widened detector; audit recall 0.94). This manuscript uses the regenerated values (pooled false-success 48.8\%, hijack-claimed 69.2\%). The Markdown draft and README still carry the previous detector's numbers (44.4\% / 63.2\%) — reconcile them to one snapshot before submitting either version.
