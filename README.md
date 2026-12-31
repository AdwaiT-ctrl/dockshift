# DockShift

**[Open the live demo](https://adwait-ctrl.github.io/dockshift/)** · Replan a Dublin bike-share shift in your browser. No sign-in or installation required.

[![Verification](https://github.com/AdwaiT-ctrl/dockshift/actions/workflows/ci.yml/badge.svg)](https://github.com/AdwaiT-ctrl/dockshift/actions/workflows/ci.yml)

**Which bikes should four crews move before the next rush hour?** An empty station prevents rentals. A full one prevents returns. DockShift estimates both risks one hour ahead, then assigns transfers that protect the donor as well as the destination.

In a replay of **84 Dublin shifts**, the forecast policy beat a reactive dispatcher on **57 shifts**. Average simulated cost fell **2.6%**, from 71.01 to 69.14 points. The tradeoff was an extra **1.20 km** of straight-line transfers per shift. Both policies had the same crew, load and distance limits.

![First recorded shift in Dublin with four selected transfers and station-level risk](docs/dispatch.svg)

[Inspect this shift](docs/shift.json) · [Explore all 588 scenario results](docs/replay.csv) · [Read the model and optimizer design](docs/architecture.md) · [Check metrics and source hashes](docs/benchmark.json)

## Try a decision

1. Pick a recorded shift and select a transfer. Match its number to the pickup on the map and follow the arrow to the delivery station. Hover over a station or tab into the map and use the arrow keys to compare predicted risk with recorded inventory.
2. Reduce crews to zero. All assignments disappear. Raise the limit and shorten the radius to see the optimizer solve a different network.
3. Compare costs against the reactive dispatcher and a hindsight bound. Switch to **Live feed** to check current operating coverage. The planner withholds live assignments when fewer than 50 stations qualify.

On 10 June 2026 at 07:00 UTC, Blackhall Place had 29 bikes and just one open dock. Grangegorman Lower (North) had no bikes and 36 open docks. DockShift assigned three bikes between them over 0.82 km. Across all four assignments, simulated cost was 87.55 against 93.03 for the reactive policy.

The [hosted planner](https://adwait-ctrl.github.io/dockshift/) uses [HiGHS WebAssembly](https://github.com/ERGO-Code/highs-js) to solve each scenario in a browser worker. The [deployment checks](https://github.com/AdwaiT-ctrl/dockshift/actions/workflows/pages.yml) compare all 588 published scenarios with the Python results. Historical replay uses the June 2026 holdout and remains available when the operator feed is stale. Live mode requests station data directly from the operator and uses the model trained through June 2026.

## Run the full pipeline locally

With Docker Engine, Compose v2 or later and Make installed, run the following commands. The first start downloads the image, packages and roughly 241 MB of station observations. No cloud account, API key, paid service or GPU is required.

```bash
git clone https://github.com/AdwaiT-ctrl/dockshift.git
cd dockshift
make up
```

The equivalent command without Make is `docker compose up --build -d --wait --wait-timeout 900`. Open the [planner](http://127.0.0.1:8088/) or [FastAPI explorer](http://127.0.0.1:8088/docs). Set `DOCKSHIFT_PORT=8090 make up` if port 8088 is occupied.

## From station reports to assignments

```mermaid
flowchart LR
  A[Smart Dublin catalog] --> B[Bronze · streamed snapshots]
  B --> C[Silver · validated observations]
  C --> D[Gold · as-of panels and labels]
  D --> E[Distributional forest]
  E --> F[MLflow and numeric model export]
  G[Live GBFS] --> H{Fresh enough?}
  H -->|yes| I[Station risks]
  H -->|no| J[Withhold live plan]
  F --> I
  I --> K[Integer optimization]
  D --> L[Held-out replay]
  L --> K
  K --> M[FastAPI dispatch console]
```

- **Data engineering** · HTTPX discovers monthly resources via CKAN. SHA-256 manifests support offline replay. DuckDB builds station snapshots at common decision times and rejects duplicate identities, malformed data and inadequate coverage. The reference run ingested 1,861,033 observations from 115 stations and quarantined 1,622.
- **Probabilistic ML** · A multi-output Extra Trees model estimates 16 cumulative probabilities per station. The optimizer uses the distributions to price every feasible load. Shared trees keep the probability curves monotone. MLflow records the splits, tuning scores, model hash and policy results in SQLite.
- **Operations research** · SciPy and HiGHS solve a maximum-weight matching problem with crew limits, exclusive station use, pickup reserves, destination capacity and distance costs. The planner rejects uncertified solutions. Small-instance tests check the answer against exhaustive enumeration.
- **Serving** · A non-root worker publishes immutable releases to a read-only FastAPI consumer. Numeric NumPy artifacts avoid executable model serialization. Every release checks inference parity against scikit-learn. The dashboard and API never send work orders.

## Evaluation

The reference run uses April–June 2026. All stations share chronological boundaries. Three expanding validation windows select the model before the final 21-day holdout, 10–30 June. A one-hour embargo keeps training outcomes outside each evaluation period.

### Forecast quality

The model scored 57,572 held-out station-hours. Each hour has two events, no available bikes and no available docks. The pooled event rate was 7.12%. Lower Brier scores are better. Higher average precision is better.

| Forecast | Brier score | Average precision | Mean squared CDF error |
| --- | ---: | ---: | ---: |
| Current inventory persists | 0.0480 | 0.463 | 0.0555 |
| Historical frequency by count, time and weekend | 0.0366 | 0.595 | 0.0445 |
| **Distributional forest** | **0.0300** | **0.782** | **0.0369** |

### Dispatch quality

The default scenario uses four crews, up to five bikes per crew and a 1.5 km radius. Each available bike or dock short of a three-unit reserve costs one point. Each transfer adds 0.04 points plus 0.20 per km and 0.05 per bike. These are explicit modeling assumptions. Points have no monetary interpretation.

| Policy | Mean shortage | Mean cost | Empty or full station sides | Transfer km |
| --- | ---: | ---: | ---: | ---: |
| No transfer | 83.27 | 83.27 | 17.79 | 0.00 |
| Reactive optimizer | 69.68 | 71.01 | 14.40 | 2.86 |
| **Forecast optimizer** | **67.57** | **69.14** | **13.68** | **4.05** |
| Hindsight lower bound | 61.04 | 62.40 | 11.01 | 3.03 |

The estimated paired advantage over reactive dispatch was **1.865 points per shift**. A 2,000-draw day bootstrap gave a 95% interval of **1.175–2.577**. Sensitivity runs with one, two, six and eight crews, a shorter radius and smaller loads all gave positive mean improvements. [Review each case](docs/replay.csv).

**Where it lost.** On 21 June at 18:00 UTC, the forecast policy scored 88.65 against 84.27 for reactive dispatch. It moved the same 12 bikes farther and left four additional units of shortage.

**What the experiment measures.** Each replay applies an isolated transfer plan to the recorded state one hour later. Historical operator activity is already embedded in those counts. The experiment cannot establish causal effects on ridership, trips saved or field costs. Lines connect stations directly and exclude depot travel, traffic and loading time. A model trained on spring and summer data may behave differently in winter. The console shows the training cutoff.

## Local API and operations

| Request | Purpose |
| --- | --- |
| [GET /health](http://127.0.0.1:8088/health) | Release readiness, live coverage, rejected stations and expiry |
| [GET /v1/report](http://127.0.0.1:8088/v1/report) | Calibration bins, model selection, lineage, quality counts and paired results |
| [GET /v1/plan?shift=0&crews=2&load=3&radius=1](http://127.0.0.1:8088/v1/plan?shift=0&crews=2&load=3&radius=1) | Re-optimize one historical shift and compare policies |
| [GET /v1/plan?mode=live](http://127.0.0.1:8088/v1/plan?mode=live) | Fresh assignments or HTTP 503 when coverage or freshness is inadequate |

The scheduler checks for new training inputs daily and polls live status every two minutes between training runs. Use `make logs` to inspect a first start, `make refresh` for a live check and `make down` to stop the stack without deleting state. The [runbook](docs/architecture.md#operating-the-service) covers failure recovery and monitoring.

## Reproduce the published experiment

Use Python 3.12, uv 0.14.0 and Make. Native runs use `state/` separately from Docker's volume. Re-running an unchanged snapshot reuses its release. Upstream revisions can change results, so compare the manifest with [the published hashes](docs/benchmark.json).

```bash
make setup
make check
export PYTHONPATH=src
uv run --locked python -m dockshift train --end 2026-06
uv run --locked python scripts/audit.py --output state/audit
```

For a network-free replay after the first download, use the exact manifest from the reference run.

```bash
export PYTHONPATH=src
uv run --locked python -m dockshift --state state/reproduced train \
  --manifest state/bronze/manifest-72c02e678b43fb3ac270e87fe371dcca4813bfcaeff7f953287bf6eab6bb14c3.json
```

For a native console, run `make serve` with the Compose stack stopped. [The test fixtures](tests/fixtures/README.md) are compressed subsets of recorded data. CI runs offline tests and builds the container on pushes and pull requests. Weekly checks also inspect upstream contracts. Dependabot is configured for monthly dependency reviews.

## Sources and research

- [Dublinbikes API DCC](https://data.smartdublin.ie/en/dataset/dublinbikes-api) · Smart Dublin, Dublin City Council and JCDecaux. [Creative Commons Attribution](https://opendefinition.org/licenses/cc-by/). Derived artifacts filter, align and aggregate observations and add forecasts, assignments and replay scores.
- [GBFS reference](https://gbfs.org/documentation/reference/) · Service flags, station metadata and reporting times.
- [Freund et al., Data-driven rebalancing methods for bike-share systems](https://people.orie.cornell.edu/shane/pubs/BSOvernight.pdf) · Service quality and constrained bike redistribution.
- [Meinshausen, Quantile Regression Forests](https://www.jmlr.org/papers/v7/meinshausen06a.html) · Conditional distributions with trees. DockShift fits threshold indicators directly with shared trees.
