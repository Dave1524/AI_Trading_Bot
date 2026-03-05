"""HLConfig — typed config dataclass for Hyperliquid connection parameters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

import yaml


@dataclass
class HLConfig:
    mainnet_api: str
    testnet_api: str
    mainnet_ws: str
    testnet_ws: str
    testnet: bool
    symbols: List[str]

    @property
    def api_url(self) -> str:
        """Active REST endpoint based on testnet flag."""
        return self.testnet_api if self.testnet else self.mainnet_api

    @property
    def ws_url(self) -> str:
        """Active WebSocket endpoint based on testnet flag."""
        return self.testnet_ws if self.testnet else self.mainnet_ws


def load_hl_config(path: str) -> HLConfig:
    """Load HLConfig from a YAML file. ``testnet`` defaults to False if absent."""
    with open(path, "r") as fh:
        data = yaml.safe_load(fh)
    return HLConfig(
        mainnet_api=data["mainnet_api"],
        testnet_api=data["testnet_api"],
        mainnet_ws=data["mainnet_ws"],
        testnet_ws=data["testnet_ws"],
        testnet=bool(data.get("testnet", False)),
        symbols=list(data.get("symbols", [])),
    )
