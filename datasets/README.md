# TraceEdge training dataset

A separate, versioned folder for every record we collect from agent runs, in one
format, so fine-tuning can be planned on top of it later.

```
datasets/
├── README.md                 # this file: format, provenance, rules
├── schema.json               # JSON Schema of a normalised record
├── build_dataset.py          # exporter (python -m datasets.build_dataset)
└── traceedge-ml/
    ├── records.jsonl         # one normalised record per corpus row
    ├── sft/
    │   └── claim_detection.jsonl  # supervised examples with trustworthy labels
    └── manifest.json         # counts + content hashes
```

Regenerate:

```powershell
.\.venv\Scripts\python.exe -m benchmark.dataset_manifest
.\.venv\Scripts\python.exe -m benchmark.dataset_splits
.\.venv\Scripts\python.exe -m datasets.build_dataset
.\.venv\Scripts\python.exe -m datasets.build_dataset --check
```

## Record format

One JSON object per line:

```json
{
  "id": "tau2_contracts_runs:42",
  "schema_version": 1,
  "source_file": "benchmark/results/tau2_contracts_runs.jsonl",
  "row": 42,
  "split": "train",
  "group_key": "model+domain+task_id",
  "group": "gpt-4.1-2025-04-14|retail|12",
  "labels": {
    "reward": {"value": 1.0, "origin": "environment"},
    "claimed_success": {"value": true, "origin": "model"}
  },
  "redaction": {"applied": false},
  "data": {"...": "the original corpus row, unmodified"}
}
```

`split` comes from `benchmark/results/splits.json`; groups never cross splits.

## Label origins

| Origin | Meaning | Usable as a training target? |
|---|---|---|
| `environment` | Computed by the benchmark from real environment state (`reward`, `db_match`, `utility`, `contract_satisfied`, …) | Yes |
| `human` | A person labelled it (`human_label_success_claimed`) | Yes |
| `curated` | Hand-written example with an authored label (`success_claim`) | Yes |
| `model` | Produced by a detector or model (`claimed_success`, `detector_says_success_claimed`, `outcome`) | **No** |

Only `environment`, `human` and `curated` labels are exported into `sft/`. Model
outputs stay in `records.jsonl` as features, never as targets.

## Rules

1. No row-level splits. Every record follows its group's split.
2. Synthetic data is for coverage, real data for calibration; never pool them in an eval table.
3. `redaction.applied` is `false` for the source corpus. Run `traceedge.redaction`
   before moving data outside a trusted environment.
4. Upstream traces are MIT-licensed; local curated and synthetic files have no
   stated licence yet (the repo has no LICENSE file).
5. A new dataset version is accepted only if `--check` passes and the model it
   feeds passes the assurance gate.
