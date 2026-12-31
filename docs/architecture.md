# DockShift design

A dispatcher has a limited number of crews. Each crew can pick up one load from one station and deliver it to another. Which trips best protect both rentals and returns an hour from now?

```mermaid
flowchart TD
    A[Smart Dublin CKAN and historical API] --> B[Bronze snapshots and SHA-256 manifest]
    B --> C[Silver validated DuckDB station observations]
    C --> D[Gold issue times and exact one-hour labels]
    D --> E[Chronological model selection]
    E --> F[Inventory distributions]
    E --> G[MLflow SQLite and model evaluation]
    F --> H[Integer dispatch optimizer]
    H --> I[Paired policy replay]
    J[JCDecaux GBFS] --> K[Freshness and service checks]
    K --> F
    I --> L[Atomic report]
    H --> L
    L --> M[Read-only FastAPI and dispatch console]
```

## Ownership

- `src/dockshift/` contains the ingestion client, local worker, estimator, optimization, replay, serving routes and web assets.
- `src/dockshift/sql/` contains the observation and supervised-learning contracts.
- `tests/` exercises failure handling and algorithmic invariants offline.
- `docs/` holds methodology, source attribution and measured reference results.
- `state/` is private runtime storage. A single writer publishes complete snapshots for concurrent readers.

Python 3.12, DuckDB, NumPy, scikit-learn, SciPy HiGHS, MLflow with SQLite, FastAPI, Docker Compose, pytest, Ruff and GitHub Actions run without a managed service. The browser can test operating limits without issuing external work orders.

## Research basis

[Smart Dublin and Dublin City Council](https://data.smartdublin.ie/en/dataset/dublinbikes-api) publish station availability and history under Creative Commons Attribution. The [GBFS specification](https://gbfs.org/documentation/reference/) distinguishes station reporting time, availability and service flags. [Data-driven rebalancing research](https://people.orie.cornell.edu/shane/pubs/BSOvernight.pdf) motivate linking station service quality with constrained rebalancing. DockShift focuses on one-hour, one-transfer assignments. Operator interventions and latent demand cannot be identified from inventory snapshots alone.

## Time and data contracts

The [catalog client](../src/dockshift/bronze.py) accepts monthly resources on the Smart Dublin host matching the station-status filename contract. It requires three consecutive months. The catalog's modified time is a cache hint. A SHA-256 check verifies cached bytes. Use `--force` if a provider replaces data without updating its metadata. Streams are bounded and retries are limited to four attempts for network failures, HTTP 408, 429 and 5xx responses.

The historical files have five-minute timestamps without an explicit offset. The pipeline interprets these as UTC and never applies a second daylight-saving conversion. This is an assumption for comparison with GBFS epoch time. [Silver](../src/dockshift/sql/silver.sql) checks service flags, Dublin coordinate bounds, positive IDs, nonnegative integer inventories and usable capacity. Disabled positions can make bikes plus docks smaller than physical capacity. Invalid rows stay visible with a disposition. Duplicate station-time keys, unparseable identifiers or timestamps, invalid shares over 0.5%, fewer than 24 eligible days or 50 unique eligible stations per month, and less than 90% label coverage stop a build.

[Gold](../src/dockshift/sql/gold.sql) selects the last observation in the ten minutes up to a half-hour boundary. Selection precedes filtering so an old open record cannot mask a recent closure. At least 50 usable stations must be present. A label requires the same station ID, capacity and coordinates exactly 60 minutes later on this panel. The individual reports can be up to ten minutes older than either boundary. The model uses on-the-hour rows. A later missing station cannot silently disappear from the decision set.

## Model and validation

At each issue time, ten inputs describe current bikes, open docks, usable capacity, bike fraction, latitude, longitude, daily sine and cosine, weekend and weekday. The live path shares the feature function. The hourly model is evaluated on the hour. Between-hour live scores interpolate calendar inputs and have no separate validation score.

For each of bikes and docks, the response vector contains eight indicators, one for each threshold from zero through seven. A tree leaf averages those indicators. Since each training vector is nondecreasing within each side and weights are shared, averaging leaves and trees preserves monotonicity. These are truncated marginal CDFs. No independence assumption is needed because expected cost adds across station sides.

The [training code](../src/dockshift/model.py) compares three combinations of minimum leaf size and feature sampling in three expanding seven-day folds. Each candidate uses 12 trees per fold for selection. The winner uses 24 trees for the frozen evaluation model and a separate fit on all labels for serving. The seed is 731. Training requires label time strictly before the next fold starts. The final model has no access to holdout outcomes during hyperparameter selection.

Mean squared CDF error averages over 16 thresholds. Brier score averages squared risk errors at threshold zero for both sides. Average precision ranks these events. Ten equal-width bins measure weighted absolute calibration error. The empirical comparator estimates historical frequencies by side, available count capped at 16, four-hour time band and weekend. It uses five global pseudo-observations per group. Only training data contributes.

## Assignment objective

Let a station receive a signed transfer of $q$ bikes. Its available bikes increase by $q$ and its open docks decrease by $q$. Define $F_B$ and $F_D$ as the one-hour conditional CDFs for those counts. For reserve $r=3$, the expected missing reserve units are

$$
L(q) = \sum_{h=0}^{r-1} \left[F_B(h-q) + F_D(h+q)\right].
$$

For negative thresholds the CDF is zero. The expression counts missing units individually and caps each side's shortage at three. Transfers have at most five bikes, so the largest threshold is seven. For example, receiving two bikes means bike shortage depends only on the probability of zero bikes before transfer.

For each directed pair within the Haversine radius, enumerate loads from one to the crew limit. A pickup must leave two bikes at the donor. A delivery must leave two open docks at the receiver. Discard nonpositive net gains after subtracting the per-transfer, per-km and per-bike penalty. Keep the best feasible load per pair. This reduction is exact because no active constraint couples loads across assignments.

The binary optimization maximizes total expected net gain. All incoming and outgoing edges at each station sum to at most one. Selected edges cannot exceed the crew limit. This excludes chains and shared stops. The [HiGHS solver](../src/dockshift/optimize.py) uses a sparse incidence matrix, zero relative MIP gap and a three-second solve budget. A timeout fails the request. An empty assignment is feasible. Distance covers only the straight line between stops.

## Replay and statistical boundaries

Four UTC decision times per day (07, 09, 16 and 18) form independent planning scenarios. The whole shift is excluded if any selected panel station lacks an outcome. The reference run scored all 84. The reactive comparator uses current inventory as a deterministic forecast with the same optimization constraints. Hindsight uses the recorded outcome as a deterministic forecast. It is an optimistic bound for the modeled objective only.

Replay adds the chosen quantity to each receiving station's recorded future bike count, subtracts it from open docks and applies the inverse at pickup. Each resulting inventory is clipped to the station's future usable capacity. Saturation can absorb an adjustment. This endpoint approximation cannot reconstruct individual trips, lost demand or stock-flow conservation through time. The one-hour model ignores when transfers arrive. Replays do not feed altered inventories into the next shift.

The [paired bootstrap](../src/dockshift/replay.py) samples whole dates with replacement and recomputes the shift-weighted mean cost difference. It preserves within-day correlation, assumes sampled days are exchangeable and omits retraining uncertainty. The intervals are descriptive and pointwise. All seven operating configurations share the same short holdout. The cost weights are policy choices and the secondary scenarios are sensitivity checks.

## Operating the service

- A host-local file lock serializes refreshes. DuckDB rolls back failed warehouse builds. Successful evaluations save a numeric forest, compressed cases and per-run report before replacing the publication pointer. An interruption can leave a newer warehouse or tracking run than the public report. Compare the manifest in the lineage table with the report before analysis.
- The API never opens a writable database. At most two concurrent scenarios can solve per process. A saturated process returns HTTP 429. If a case is missing, inspect the worker and rerun training. The loopback API is intended for one trusted machine. It has no public authentication or internet ingress.
- Only installed, renting and returning GBFS 2.x stations with matched metadata and viable counts qualify. A station may be at most ten minutes older than the feed, with up to one minute of future clock skew. The feed expires after five minutes. The API checks expiry and release identity at request time. During a cold start, data routes return 503. During a feed outage, historical replay remains available.
- Docker state lives under `/state`. Live snapshots rotate after seven days. Historical manifests, MLflow records and published releases are retained. Monitor disk usage with `docker compose exec -T worker du -sh /state`. Logs identify malformed upstream rows, incomplete partitions and failed retraining. After a source correction, use `docker compose exec -T worker python -m dockshift train --force` and `make refresh`.
- For a native fit, inspect MLflow with the following command. SQLite tracking is local. The slim runtime does not need an MLflow web server.

```bash
uv run --locked python - <<'PY'
from pathlib import Path
from mlflow import MlflowClient
client = MlflowClient(tracking_uri=f"sqlite:///{Path('state/mlflow.db').resolve()}")
experiment = client.get_experiment_by_name("dockshift")
for run in client.search_runs([experiment.experiment_id], max_results=5):
    print(run.info.run_id, run.info.status, run.data.metrics.get("forest_brier"))
PY
```

When publishing a new benchmark, run `PYTHONPATH=src uv run --locked python scripts/audit.py` from a native online training directory with the matching manifest under `state/bronze/`. Run `uv run --locked python scripts/figure.py` to redraw the first-shift diagram. Check changes to the evidence files, attribution, time window, costs and interpretation before committing.

## Interface design

The dashboard design follows [Unslop](https://github.com/heydamir/unslop) by Damir Sokolovsky, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
