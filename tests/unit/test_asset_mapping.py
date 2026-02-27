"""Unit tests for data_pipeline.asset_mapping."""

import pytest

from data_pipeline.asset_mapping import slug_to_asset


class TestSlugToAsset:
    def test_btc_slug(self):
        assert slug_to_asset("btc-updown-5m") == "btc"

    def test_eth_slug(self):
        assert slug_to_asset("eth-updown-5m") == "eth"

    def test_sol_slug(self):
        assert slug_to_asset("sol-updown-5m") == "sol"

    def test_bitcoin_in_question(self):
        assert slug_to_asset("some-market", "Will Bitcoin go up?") == "btc"

    def test_ethereum_in_question(self):
        assert slug_to_asset("some-market", "Will Ethereum go up?") == "eth"

    def test_solana_in_question(self):
        assert slug_to_asset("some-market", "Will Solana go up?") == "sol"

    def test_unknown_returns_none(self):
        assert slug_to_asset("some-random-slug", "random question") is None

    def test_empty_strings(self):
        assert slug_to_asset("", "") is None

    def test_case_insensitive(self):
        assert slug_to_asset("BTC-UpDown-5m") == "btc"
        assert slug_to_asset("ETH-UpDown-5m") == "eth"
        assert slug_to_asset("SOL-UpDown-5m") == "sol"
