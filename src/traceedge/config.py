from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    tenant_id: str = "default"
    storage_path: str = "traceedge.db"
    storage: str = "sqlite"
    redaction: str = "enforce"
    claim_parser: str = "local"
    contract_dir: str = "./contracts"


def load_config() -> Config:
    return Config(
        tenant_id=os.getenv("TRACEEDGE_TENANT", "default"),
        storage_path=os.getenv("TRACEEDGE_DB", "traceedge.db"),
        storage=os.getenv("TRACEEDGE_STORAGE", "sqlite"),
        redaction=os.getenv("TRACEEDGE_REDACTION", "enforce"),
        claim_parser=os.getenv("TRACEEDGE_CLAIM_PARSER", "local"),
        contract_dir=os.getenv("TRACEEDGE_CONTRACTS", "./contracts"),
    )
