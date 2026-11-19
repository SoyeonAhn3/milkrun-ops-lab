🌐 [한국어](./README_ko.md) | [English](./README.md)

# MilkRun Ops Lab
> A milk-run operations simulator that checks supplier reassignment and route consolidation against hard constraints and compares expected cost, built on a public VRPTW benchmark.

## Overview

Milk-run planners need to know whether moving a supplier or dropping an underused route still meets capacity, pickup windows and the FC return deadline, and what it does to cost. This project builds, for each of three sidos (Seoul, Gyeonggi, Gyeongnam), one FC with a fixed 6-route baseline and a verified 6 → 5 consolidation case from the Solomon C101 benchmark, and checks every plan with an independent validator rather than trusting the solver.

This is a portfolio/demo project. All data is a public benchmark with stated demo conditions, not real dispatch data, and all costs are expected values from a cost index.

Current state: Phase 3 (comparison and AI) is done. Every screen picks a sido next to its title. Two Streamlit screens (Overview, Route Management) show the baseline; their numbers come from DuckDB SQL and are cross-checked by tests against the Python calculation and the fixed files. A third screen (Simulation) lets you move suppliers, take routes out of service and change demand, then re-solves the touched routes, validates the whole plan and compares it with the baseline. Simulation work is kept separately per sido. A validated simulation can be saved for the browser session, and a fourth screen (Scenario History) compares any two plans, re-opens a saved plan for editing and downloads the comparison as CSV/JSON. Every screen has an AI Analyst panel that answers through three read-only tools over the same calculations; without an API key it shows the calculation summary only.

## Table of Contents
- [How It Works](#how-it-works)
- [Data and Demo Conditions](#data-and-demo-conditions)
- [Tech Stack](#tech-stack)
- [Quick Start](#quick-start)
- [Tests](#tests)
- [Project Structure](#project-structure)
- [Documents](#documents)
- [Current Status](#current-status)
- [Limitations](#limitations)

## How It Works

```text
data/raw/c101.txt (100 customers → suppliers S01–S100)
  ↓ split into three sidos by the customer numbers in data/config/sido.json (Seoul 25, Gyeonggi 27, Gyeongnam 28; 80 in total)
  ↓ per sido: sort suppliers by angle around the FC
  ↓ solve every contiguous group of ≥ 3 suppliers with OR-Tools (one vehicle, time windows)
  ↓ re-check each route with an independent time/load reconstruction (constraints V01–V09)
  ↓ try every way to cut the line into 6 sectors → keep plans with underloaded, normal and capacity-risk routes
  ↓ for each, remove one underloaded route and reassign its suppliers → keep the largest verified saving
  ↓ pick a capacity that passes in all three sidos → write data/demo/<sido>/ (baseline_routes.json, known_improvement.json, suppliers.csv, vehicles.csv)
  ↓ load the fixed files into in-memory DuckDB tables and compute route, stop and plan KPIs with SQL
  ↓ Streamlit screens (selected sido only): Overview (KPIs, routes to check first, route table), Route Management (route map, constraint review, timeline, supplier table) and Simulation (operations → re-solve touched routes → validate the whole plan → compare baseline and expected), times shown on a virtual clock (06:00–16:18)
  ↓ save a validated draft as a fixed copy (session only) → Scenario History: compare two plans, re-edit, CSV/JSON
  ↓ AI Analyst panel: Claude answers by calling read-only tools on the plans the screen allows (numbers come from the tools only)
```

## Data and Demo Conditions

| Item | Value |
|------|-------|
| Source | Solomon VRPTW C101, 80 of its 100 customers (three sidos) — `https://raw.githubusercontent.com/CervEdin/solomon-vrptw-benchmarks/main/c/1/c101.txt` |
| SHA-256 | `bb9cc415285b1f18ed5ba1428c1caa9e31e880c72c7561587b061266229cf077` (checked by a test) |
| Vehicle capacity | **120** (demo condition; the benchmark uses 200). Capacities 110–150 were compared and all passed; 120 was kept |
| Sidos | Seoul (S01–S25, R01–R06) · Gyeonggi (S26–S52, R07–R12) · Gyeongnam (S70, S71, S73, S76–S100, R13–R18). One FC and 6 vehicles per sido; no supplier moves between sidos |
| Suppliers per route | At least 3 |
| Distance / time | Euclidean distance; travel time = distance (benchmark units, no clock conversion) |
| Cost (`cost-v1`) | Fixed cost 100 per active vehicle + 1 per distance unit (cost index, not currency) |
| Load bands | Underloaded < 50%, capacity risk ≥ 90% |
| Addresses | Each route gets a real district name in its sido as a **virtual placement address** (FCs assumed at Seoul Yeongdeungpo-gu, Gyeonggi Uijeongbu-si and Gyeongnam Jinju-si; all three share the benchmark's single FC coordinate). Not real locations |

Fixed results at capacity 120 (6 routes per sido; each improvement case moves the three suppliers of an underloaded route to a neighbouring route and deactivates it, passing all constraints):

| Sido | Baseline expected total cost | Improvement case | Expected saving |
|------|------|------|------|
| Seoul | 917.05 | R05 deactivated, S21·S22·S23 → R06 | 123.89 (−13.5%) |
| Gyeonggi | 960.67 | R11 deactivated, S43·S44·S45 → R10 | 140.95 (−14.7%) |
| Gyeongnam | 1139.06 | R13 deactivated, S77·S79·S80 → R15 | 149.76 (−13.1%) |

## Tech Stack

| Technology | Role | Why |
|------------|------|-----|
| Python 3.12 | All calculation code and scripts | Versions in `requirements.txt` are pinned for 3.12 |
| Google OR-Tools | Visit order of a single route under time windows | Handles time-window routing; results are re-validated by own code |
| pytest | Hand-calculated examples, fixed-file checks, regeneration checks | Keeps the risk-area calculations (load, time, cost) under test |
| DuckDB · pandas | Load the fixed files as in-memory tables and compute the screen KPIs in SQL | The same SQL also runs on simulated plans; cross-checked against Python |
| Streamlit | Overview, Route Management and Simulation screens, screen tests (`AppTest`) | Calculation stays in `core/`; pages only draw |
| Plotly | Route map (coordinate plane) and visit timeline | Zoom/pan and hover details |
| Anthropic Claude API (`anthropic`, model `claude-opus-5-5`) | AI Analyst panel and the real AI evaluation | Tool use with strict schemas; the question loop is our own code so it can be tested with a fake client |

## Quick Start

Prerequisites: Python 3.12. The virtual environment lives outside OneDrive.

```bat
python -m venv %USERPROFILE%\.venvs\milkrun-ops-lab
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m pip install -r requirements.txt
```

Rebuild the demo data from the raw file (run from the repository root):

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m scripts.build_demo_data
```

It prints a capacity comparison table per sido, picks a capacity that passes in all three, prints each sido's S2/S3 scenario results and route addresses, and rewrites `data/demo/<sido>/`. If any sido has no S2/S3 target, it stops without writing any file. Running it again produces the same files.

Run the screens (from the repository root). The first screen is Overview:

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m streamlit run app.py
```

Optional: to use the AI Analyst panel, put an Anthropic API key in `.streamlit/secrets.toml` (git-ignored) or in the `ANTHROPIC_API_KEY` environment variable. Without a key the panel shows the calculation summary only. Questions are limited to 5 per browser session and 10 per day for the whole app (`data/config/ai_settings.json`).

```toml
ANTHROPIC_API_KEY = "sk-ant-..."
```

Run the real AI evaluation (needs the key and costs money; the 13 questions cost about $0.54 on 2026-11-19). It asks each question in a new conversation and writes `docs/ai-eval/eval-YYYY-MM-DD.md` (overwritten on the same day); the verdicts are filled in by a person:

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m scripts.run_ai_eval
```

## Tests

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m pytest
```

257 tests (fixed-file checks run per sido; no test calls the real API): raw-file hash, sido definitions (no shared customer numbers), hand-calculated constraint examples (V01–V09, V11), load-band boundaries, solver rounding safety, operation replay, the capacity-120 search against a precomputed exact search, checks that the fixed files match recomputation and regeneration, DuckDB SQL KPIs = Python = fixed files, virtual-clock rounding, chart values, simulation (S1 reproduction, S2 no solution found, S3 proven infeasible, Undo, revision and save lock), saved plans and comparisons (snapshots unchanged by later edits, demand condition, CSV/JSON), AI tools (allowlist, stale input revision, numbers = screen numbers), the AI question loop with a fake client (tool limit, stop reasons, API errors), and screen text, sido and route selection, per-sido drafts, saving, Scenario History, re-edit and the AI panel (`AppTest`).

## Project Structure

```text
milkrun-ops-lab/
├── app.py                     # Streamlit entry point (menu)
├── pages/                     # screens: overview.py (Overview), route_management.py (Route Management), simulation.py (Simulation Studio), scenario_history.py (Scenario History)
├── ui/                        # baseline cache, shared screen parts, Plotly charts, AI panel (ai_panel.py)
├── core/                      # calculation, no UI
│   ├── data_loader.py         # raw benchmark, rules, sido definitions, supplier CSV
│   ├── constraint_validator.py# independent time/load reconstruction, V01–V09 and V11
│   ├── analytics.py           # utilization bands, cost-v1, DuckDB tables and KPI SQL
│   ├── virtual_clock.py       # time units → virtual clock text
│   ├── route_optimizer.py     # OR-Tools single-route solver
│   ├── reassignment.py        # replay supplier moves / route deactivation / demand changes
│   ├── simulation.py          # draft, status decision, before/after comparison, presets S1–S3
│   ├── scenarios.py           # saved plan snapshots, two-plan comparison, shared wording, CSV/JSON
│   └── baseline_generator.py  # sector baseline search, improvement search, addresses
├── ai/                        # AI Analyst: tools.py (context, read-only tools), analyst.py (question loop), prompts.py
├── scripts/
│   ├── build_demo_data.py     # builds data/demo/
│   └── run_ai_eval.py         # real AI evaluation (13 questions)
├── data/
│   ├── raw/c101.txt           # original benchmark, never edited
│   ├── config/                # operating rules, sido definitions (sido.json) with virtual address candidates, AI settings (ai_settings.json)
│   └── demo/<sido>/           # per sido (seoul, gyeonggi, gyeongnam): fixed baseline and improvement case (generated)
├── tests/                     # pytest
├── plan/                      # MVP plan
├── docs/phases/               # phase completion records
├── docs/ai-eval/              # real AI evaluation results
└── .streamlit/config.toml     # screen theme
```

## Documents

| Document | Content |
|----------|---------|
| `plan/milkrun_ops_lab_mvp_plan_v2.md` | MVP plan v2.7: data, KPIs, domain rules, screens, AI policy, acceptance tests, stages |
| `docs/phases/phase-0.md` | Phase 0 record: capacity comparison, selected baseline, improvement case, S2/S3 results, decisions |
| `docs/phases/phase-1.md` | Phase 1 record: DuckDB tables, SQL KPIs and cross-checks, virtual clock rule, screen layout, decisions |
| `docs/phases/phase-2.md` | Phase 2 record: operation-replay draft, status decision, draft KPI SQL, verified numbers (S1–S3), simulation screen, decisions |
| `docs/phases/phase-2.5.md` | Phase 2.5 record: three sido definitions, verified numbers per sido (baseline cost, S1 saving, S2/S3 targets, route addresses), decisions |
| `docs/phases/phase-3.md` | Phase 3 record: saved plans and comparison, AI loop structure, verified numbers (SC-001, SC-002 with changed demand), AI evaluation results and cost, decisions, differences from the plan |
| `docs/ai-eval/eval-2026-11-19.md` | Real AI evaluation: 13 questions with context, tool calls, answers, tokens and verdicts (all passed) |

## Current Status

<!-- phase-status:start -->
| Phase | Status | Deliverable |
|-------|--------|-------------|
| Phase 0 — Data and operating rules | ✅ Done | Fixed 6-route baseline and verified 6 → 5 consolidation (−13.5% expected cost), reproducible by script and tests |
| Phase 1 — Analytics and current-state screens | ✅ Done | DuckDB KPIs, Overview and Route Management screens for the baseline |
| Phase 2 — Core simulator | ✅ Done | Draft/Undo, supplier moves and demand changes, route recalculation, validation and before/after comparison |
| Phase 2.5 — Sido expansion | ✅ Done | 6-route baseline, improvement case and preset scenarios for each of Seoul, Gyeonggi and Gyeongnam; sido picker on all screens; per-sido drafts |
| Phase 3 — Comparison and AI | ✅ Done | Scenario history with saved copies and export, AI Analyst panel with guardrails |
| Phase 4 — Demo deployment | 📋 Planned | Streamlit Community Cloud demo with secrets and request limits |
<!-- phase-status:end -->

## Limitations

- Saved plans live only in the browser session (refresh loses them; download to keep), and a downloaded JSON cannot be loaded back
- When a route is taken out of service, its suppliers must be moved by hand; there is no automatic redistribution or move suggestion, and visit order cannot be edited by hand
- The AI only explains calculated results; it cannot change a plan or run a simulation. The daily question count is kept in server memory and resets when the app restarts
- Benchmark data with demo conditions (capacity 120), not real dispatch data; distances and times are benchmark units
- Addresses are virtual placements chosen by direction; the district bearings are approximations. All three sidos share the benchmark's single FC coordinate
- Suppliers cannot move between sidos, and there is no combined or cross-sido comparison screen
- OR-Tools runs a local search (greedy descent), so a route result is not proven optimal, and "no solution found" does not prove infeasibility
- Only the fixed improvement case is guaranteed to reproduce; other changes may fail (for example, Seoul's S2 move of S15 to R03 found no solution)

---
<p align="center">Made with AI-assisted development</p>
