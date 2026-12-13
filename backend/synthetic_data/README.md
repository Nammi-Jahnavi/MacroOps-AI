# Synthetic operational dataset generator

This tool creates a deterministic, synthetic-only dataset for development and
future SLA-risk work. It writes CSV and JSON files only. It does not import the
application database session, connect to PostgreSQL, modify records, or train a
model.

## Regenerate

From `backend`:

```powershell
python -m synthetic_data.generate_dataset
```

The default seed is `20261210`; the fixed observation cutoff is
`2026-12-10T00:00:00Z`, and the order window starts at `2025-06-10T00:00:00Z`.
With the same seed and order count, generated CSV contents and IDs are
reproducible.
Generated promise windows use 24, 36, 48, and 72 hour service levels with
5%, 10%, 30%, and 55% sampling weights. Breach labels are calculated from
timestamps and are not sampled directly.

The default destination is
`backend/generated/synthetic_operational_v1_seed_20261210`. The generator
refuses to write to any existing destination. To create a second copy without
overwriting files, specify a new path:

```powershell
python -m synthetic_data.generate_dataset `
  --seed 20261210 `
  --orders 5000 `
  --output generated/synthetic_operational_v1_seed_20261210_copy
```

Validate a generation without writing files:

```powershell
python -m synthetic_data.generate_dataset --validate-only
```

## Output files

The entity CSVs (`warehouses.csv`, `products.csv`, `inventory.csv`,
`delivery_partners.csv`, `orders.csv`, `order_items.csv`,
`pick_pack_tasks.csv`, `deliveries.csv`, and `exceptions.csv`) use the current
operational model field names. Every row is synthetic and uses `SYN-` business
keys. They are standalone exports, not a dump or copy of existing database
records.

`feature_snapshots.csv` contains only information represented as available at
the pre-assignment prediction point. Every synthetic feature is explicitly
named with the `simulated_` prefix. In particular, distance, partner
availability, inventory history, and warehouse workload are generated
simulations, not measured observations. Outcome fields are deliberately kept
out of this file.

`sla_labels.csv` is separate from the features. It contains the outcome,
promise, and target label used to validate label derivation. A delivered order
is breached only when `delivered_at > promised_delivery_at`. An undelivered
order is labeled breached only when its promise has passed at the fixed
cutoff. An undelivered order whose promise is still in the future is marked
`CENSORED` with an empty target.

`dataset_summary.json` records row counts, label distributions, fixed
timestamps, and field provenance. CSV files are UTF-8 with a byte-order mark
for spreadsheet compatibility.

## Operational import

Use the dedicated importer for read-only validation or transactional insertion:

```powershell
python -m synthetic_data.import_operational_dataset
python -m synthetic_data.import_operational_dataset --apply
```

The first command is always a dry-run. The `--apply` flag is required for
writes. The importer verifies `current_database()` is `macroops_backend`,
refuses any other database, never creates or migrates tables, and performs
one transaction for all application inserts. It imports only the nine
operational CSV files; `feature_snapshots.csv` and `sla_labels.csv` remain
outside the application database workflow.
