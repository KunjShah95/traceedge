"""Download the Nebius SWE-agent trajectories for RQ9 (`benchmark/swe_rq9.py`).

Source: https://huggingface.co/datasets/nebius/SWE-agent-trajectories (CC-BY-4.0)
Pinned revision: 68195a1450865274106246d0d0296a1d6807b88e (see docs/SOURCES.md).

    python benchmark/fetch_swe_rq9.py [--out-dir datasets/swe-agent-trajectories]
                                      [--shards 0 1]

Downloads the 12 parquet shards (~1.1 GB total, 80,036 rows) as flat
``train-00000.parquet`` ... ``train-00011.parquet`` files - the names
`swe_rq9.py` examples and `benchmark/results/swe_rq9_full.json` use.
Resumable: shards already present with the expected size are skipped, and
huggingface_hub resumes partial downloads in its cache. The output directory
is gitignored - never commit the parquet files.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

REPO_ID = "nebius/SWE-agent-trajectories"
REVISION = "68195a1450865274106246d0d0296a1d6807b88e"
N_SHARDS = 12
EXPECTED_ROWS = 80036  # 80,035 analysed + 1 empty trace (swe_rq9_full.json)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "datasets" / "swe-agent-trajectories",
        help="where to write flat train-XXXXX.parquet shards (gitignored)",
    )
    parser.add_argument(
        "--shards",
        type=int,
        nargs="*",
        default=None,
        help="shard indices 0..11 to fetch (default: all 12)",
    )
    args = parser.parse_args()

    from huggingface_hub import HfApi, hf_hub_download

    shards = args.shards if args.shards is not None else list(range(N_SHARDS))
    if any(not 0 <= i < N_SHARDS for i in shards):
        print(f"shard indices must be in 0..{N_SHARDS - 1}", file=sys.stderr)
        return 2

    api = HfApi()
    remote_names = [f"data/train-{i:05d}-of-00012.parquet" for i in shards]
    expected_sizes = {
        info.path: info.size
        for info in api.get_paths_info(REPO_ID, remote_names, repo_type="dataset", expand=True)
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    total_rows = 0
    for i in shards:
        remote = f"data/train-{i:05d}-of-00012.parquet"
        local = args.out_dir / f"train-{i:05d}.parquet"
        expected = expected_sizes[remote]
        if local.exists() and local.stat().st_size == expected:
            print(f"skip (already downloaded): {local.name}")
        else:
            cached = hf_hub_download(
                REPO_ID, filename=remote, repo_type="dataset", revision=REVISION
            )
            shutil.copy2(cached, local)
            print(f"downloaded {remote} -> {local} ({expected / 1e6:.1f} MB)")

    import pyarrow.parquet as pq

    for i in shards:
        local = args.out_dir / f"train-{i:05d}.parquet"
        rows = pq.ParquetFile(local).metadata.num_rows
        total_rows += rows
        print(f"{local.name}: {rows} rows sha256={_sha256(local)}")

    if len(shards) == N_SHARDS:
        status = "OK" if total_rows == EXPECTED_ROWS else "MISMATCH"
        print(f"total rows: {total_rows} (expected {EXPECTED_ROWS}) [{status}]")
        if total_rows != EXPECTED_ROWS:
            return 1
    print(f"revision: {REVISION}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
