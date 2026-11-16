🌐 [한국어](./README_ko.md) | [English](./README.md)

# MilkRun Ops Lab
> A milk-run operations simulator that checks supplier reassignment and route consolidation against hard constraints and compares expected cost, built on a public VRPTW benchmark.

## Overview

Milk-run planners need to know whether moving a supplier or dropping an underused route still meets capacity, pickup windows and the FC return deadline, and what it does to cost. This project builds a fixed 6-route baseline and a verified 6 → 5 consolidation case from the Solomon C101 benchmark, and checks every plan with an independent validator rather than trusting the solver.

This is a portfolio/demo project. All data is a public benchmark with stated demo conditions, not real dispatch data, and all costs are expected values from a cost index.

Current state: Phase 2 (core simulator) is done. Two Streamlit screens (Overview, Route Management) show the baseline; their numbers come from DuckDB SQL and are cross-checked by tests against the Python calculation and the fixed files. A third screen (Simulation) lets you move suppliers, take routes out of service and change demand, then re-solves the touched routes, validates the whole plan and compares it with the baseline. Saving scenarios and the AI panel are not built yet.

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
data/raw/c101.txt (first 25 customers → suppliers S01–S25)
  ↓ sort suppliers by angle around the FC
  ↓ solve every contiguous group of ≥ 3 suppliers with OR-Tools (one vehicle, time windows)
  ↓ re-check each route with an independent time/load reconstruction (constraints V01–V09)
  ↓ try every way to cut the line into 6 sectors → keep plans with underloaded, normal and capacity-risk routes
  ↓ for each, remove one underloaded route and reassign its suppliers → keep the largest verified saving
  ↓ write data/demo/ (baseline_routes.json, known_improvement.json, suppliers.csv, vehicles.csv)
  ↓ load the fixed files into in-memory DuckDB tables and compute route, stop and plan KPIs with SQL
  ↓ Streamlit screens: Overview (KPIs, routes to check first, route table) and Route Management (route map, constraint review, timeline, supplier table), times shown on a virtual clock (06:00–16:18)
```

## Data and Demo Conditions

| Item | Value |
|------|-------|
| Source | Solomon VRPTW C101, first 25 customers — `https://raw.githubusercontent.com/CervEdin/solomon-vrptw-benchmarks/main/c/1/c101.txt` |
| SHA-256 | `bb9cc415285b1f18ed5ba1428c1caa9e31e880c72c7561587b061266229cf077` (checked by a test) |
| Vehicle capacity | **120** (demo condition; the benchmark uses 200). Capacities 110–150 were compared and all passed; 120 was kept |
| Suppliers per route | At least 3 |
| Distance / time | Euclidean distance; travel time = distance (benchmark units, no clock conversion) |
| Cost (`cost-v1`) | Fixed cost 100 per active vehicle + 1 per distance unit (cost index, not currency) |
| Load bands | Underloaded < 50%, capacity risk ≥ 90% |
| Addresses | Each route gets a real Korean district name as a **virtual placement address** (FC assumed at Seoul Yeongdeungpo-gu). Not real locations |

Fixed result at capacity 120: 6 routes, expected total cost 917.05. Moving the three suppliers of underloaded route R05 to R06 and deactivating R05 passes all constraints and lowers expected total cost to 793.16 (−13.5%).

## Tech Stack

| Technology | Role | Why |
|------------|------|-----|
| Python 3.12 | All calculation code and scripts | Versions in `requirements.txt` are pinned for 3.12 |
| Google OR-Tools | Visit order of a single route under time windows | Handles time-window routing; results are re-validated by own code |
| pytest | Hand-calculated examples, fixed-file checks, regeneration checks | Keeps the risk-area calculations (load, time, cost) under test |
| DuckDB · pandas | Load the fixed files as in-memory tables and compute the screen KPIs in SQL | The same SQL also runs on simulated plans; cross-checked against Python |
| Streamlit | Overview and Route Management screens, screen tests (`AppTest`) | Calculation stays in `core/`; pages only draw |
| Plotly | Route map (coordinate plane) and visit timeline | Zoom/pan and hover details |

`requirements.txt` also pins anthropic for Phase 3; it is not used yet.

## Quick Start

Prerequisites: Python 3.12. The virtual environment lives outside OneDrive.

```bat
python -m venv %USERPROFILE%\.venvs\milkrun-ops-lab
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m pip install -r requirements.txt
```

Rebuild the demo data from the raw file (run from the repository root; about one minute):

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m scripts.build_demo_data
```

It prints the capacity comparison table, the chosen capacity, the S2/S3 scenario results and the route addresses, and rewrites `data/demo/`. Running it again produces the same files.

Run the screens (from the repository root). The first screen is Overview:

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m streamlit run app.py
```

## Tests

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m pytest
```

81 tests: raw-file hash, hand-calculated constraint examples (V01–V09), load-band boundaries, solver rounding safety, operation replay, the capacity-120 search against a precomputed exact search, checks that the fixed files match recomputation and regeneration, DuckDB SQL KPIs = Python = fixed files, virtual-clock rounding, chart values, and screen text, route selection and links (`AppTest`).

## Project Structure

```text
milkrun-ops-lab/
├── app.py                     # Streamlit entry point (menu)
├── pages/                     # screens: overview.py (Overview), route_management.py (Route Management), simulation.py (Simulation Studio)
├── ui/                        # baseline cache, shared screen parts, Plotly charts
├── core/                      # calculation, no UI
│   ├── data_loader.py         # raw benchmark, rules, sido definitions, supplier CSV
│   ├── constraint_validator.py# independent time/load reconstruction, V01–V09 and V11
│   ├── analytics.py           # utilization bands, cost-v1, DuckDB tables and KPI SQL
│   ├── virtual_clock.py       # time units → virtual clock text
│   ├── route_optimizer.py     # OR-Tools single-route solver
│   ├── reassignment.py        # replay supplier moves / route deactivation / demand changes
│   ├── simulation.py          # draft, status decision, before/after comparison, presets S1–S3
│   └── baseline_generator.py  # sector baseline search, improvement search, addresses
├── scripts/build_demo_data.py # builds data/demo/
├── data/
│   ├── raw/c101.txt           # original benchmark, never edited
│   ├── config/                # operating rules, sido definitions (sido.json) with virtual address candidates
│   └── demo/<sido>/           # per sido (seoul, gyeonggi, gyeongnam): fixed baseline and improvement case (generated)
├── tests/                     # pytest
├── plan/                      # MVP plan
├── docs/phases/               # phase completion records
└── .streamlit/config.toml     # screen theme
```

## Documents

| Document | Content |
|----------|---------|
| `plan/milkrun_ops_lab_mvp_plan_v2.md` | MVP plan v2.5: data, KPIs, domain rules, screens, AI policy, acceptance tests, stages |
| `docs/phases/phase-0.md` | Phase 0 record: capacity comparison, selected baseline, improvement case, S2/S3 results, decisions |
| `docs/phases/phase-1.md` | Phase 1 record: DuckDB tables, SQL KPIs and cross-checks, virtual clock rule, screen layout, decisions |
| `docs/phases/phase-2.md` | Phase 2 record: operation-replay draft, status decision, draft KPI SQL, verified numbers (S1–S3), simulation screen, decisions |

## Current Status

<!-- phase-status:start -->
| Phase | Status | Deliverable |
|-------|--------|-------------|
| Phase 0 — Data and operating rules | ✅ Done | Fixed 6-route baseline and verified 6 → 5 consolidation (−13.5% expected cost), reproducible by script and tests |
| Phase 1 — Analytics and current-state screens | ✅ Done | DuckDB KPIs, Overview and Route Management screens for the baseline |
| Phase 2 — Core simulator | ✅ Done | Draft/Undo, supplier moves and demand changes, route recalculation, validation and before/after comparison |
| Phase 3 — Comparison and AI | 📋 Planned | Scenario history with saved copies and export, AI Analyst panel with guardrails |
| Phase 4 — Demo deployment | 📋 Planned | Streamlit Community Cloud demo with secrets and request limits |
<!-- phase-status:end -->

## Limitations

- Simulated plans cannot be saved or exported yet, and there is no AI panel; when a route is taken out of service, its suppliers must be moved by hand (no automatic redistribution)
- Benchmark data with demo conditions (capacity 120), not real dispatch data; distances and times are benchmark units
- Addresses are virtual placements chosen by direction; the district bearings are approximations
- OR-Tools runs a local search (greedy descent), so a route result is not proven optimal, and "no solution found" does not prove infeasibility
- Only the fixed improvement case is guaranteed to reproduce; other changes may fail (for example, the S2 move of S15 to R03 found no solution)

---
<p align="center">Made with AI-assisted development</p>
