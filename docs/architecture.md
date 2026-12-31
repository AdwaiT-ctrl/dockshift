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
