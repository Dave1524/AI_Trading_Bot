"""HLExchangeClient — signs and submits orders to Hyperliquid exchange API — HL-PR-17.

Testnet-only unless HYPERLIQUID_ALLOW_MAINNET=1 env var is set.
All HTTP calls use 10s timeout.
Private key must be provided via HYPERLIQUID_PRIVATE_KEY env var or explicit argument.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import uuid
from typing import Any, Literal

import requests
from eth_account import Account
from eth_account.messages import encode_defunct

from domain.events import OrderAck
from domain.types import Side
from execution.errors import RejectError, RetryableError
from execution.nonce import NonceAllocator
from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.meta import HLMeta

logger = logging.getLogger(__name__)

# Exchange endpoint path (appended to config.api_url base)
_EXCHANGE_PATH = "/exchange"


def _exchange_url(api_url: str) -> str:
    """Derive the exchange POST URL from the info API base URL."""
    # e.g. https://api.hyperliquid-testnet.xyz/info → .../exchange
    base = api_url.rstrip("/")
    if base.endswith("/info"):
        base = base[: -len("/info")]
    return base + _EXCHANGE_PATH


class HLExchangeClient:
    """Signs and submits orders to Hyperliquid exchange API.

    Testnet-only unless HYPERLIQUID_ALLOW_MAINNET=1 env var is set.
    All HTTP calls use 10s timeout. Uses nonce_allocator for replay protection.

    Raises:
        ValueError: if config.testnet=False and HYPERLIQUID_ALLOW_MAINNET env var is not set.
    """

    def __init__(
        self,
        config: HLConfig,
        private_key: str,
        nonce_allocator: NonceAllocator,
        meta: HLMeta,
    ) -> None:
        if not config.testnet and not os.getenv("HYPERLIQUID_ALLOW_MAINNET"):
            raise ValueError(
                "Mainnet requires HYPERLIQUID_ALLOW_MAINNET=1 env var to be set. "
                "Set HLConfig.testnet=True for non-production use."
            )
        self._config = config
        self._account = Account.from_key(private_key)
        self._nonce = nonce_allocator
        self._meta = meta
        self._exchange_url = _exchange_url(config.api_url)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def place_order(
        self,
        symbol: str,
        side: Side,
        size: float,
        price: float,
        order_type: str = "Limit",
        reduce_only: bool = False,
        cloid: str | None = None,
        trigger_px: float | None = None,
        tpsl: Literal["sl", "tp"] | None = None,
        is_market: bool = False,
    ) -> OrderAck:
        """Place an order. Returns OrderAck with status 'filled'/'open'/'rejected'.

        A protective stop / take-profit is placed by passing ``tpsl`` ("sl"|"tp")
        and ``trigger_px`` (SPEC-009 S8.1); ``is_market=True`` makes it a
        stop-MARKET (reduce-only, get OUT). Existing call sites (no trigger args)
        are unchanged.
        """
        asset_cfg = self._meta.get(symbol)
        cloid = cloid or str(uuid.uuid4())
        nonce = self._nonce.next()

        is_buy = side == Side.LONG
        order_spec: dict[str, Any] = {
            "a": asset_cfg.asset_id,
            "b": is_buy,
            "p": str(price),
            "s": str(size),
            "r": reduce_only,
            "t": self._order_type_payload(order_type, trigger_px, tpsl, is_market),
            "cloid": cloid,
        }

        action: dict[str, Any] = {
            "type": "order",
            "orders": [order_spec],
            "grouping": "na",
        }

        signature = self._sign_action(action, nonce)
        payload = {
            "action": action,
            "nonce": nonce,
            "signature": signature,
            "vaultAddress": None,
        }

        response = self._post(self._exchange_url, payload)
        return self._parse_order_response(response, symbol, side, price, size, nonce)

    def cancel_order(self, symbol: str, order_id: str) -> bool:
        """Cancel by order_id. Returns True on success."""
        asset_cfg = self._meta.get(symbol)
        nonce = self._nonce.next()

        action: dict[str, Any] = {
            "type": "cancel",
            "cancels": [{"a": asset_cfg.asset_id, "o": int(order_id)}],
        }
        signature = self._sign_action(action, nonce)
        payload = {
            "action": action,
            "nonce": nonce,
            "signature": signature,
            "vaultAddress": None,
        }

        response = self._post(self._exchange_url, payload)
        statuses = (
            response.get("response", {}).get("data", {}).get("statuses", [])
        )
        if not statuses:
            return False
        return statuses[0] == "success"

    def cancel_all(self, symbol: str | None = None) -> int:
        """Cancel all open orders for symbol (or all symbols). Returns count cancelled."""
        nonce = self._nonce.next()

        if symbol is not None:
            asset_cfg = self._meta.get(symbol)
            action: dict[str, Any] = {
                "type": "cancelByCloid",
                "cancels": [],
                "asset": asset_cfg.asset_id,
            }
        else:
            action = {
                "type": "cancelByCloid",
                "cancels": [],
            }

        # Use a bulk cancel action type; for MVP send empty list which signals all
        # The real Hyperliquid API doesn't have a true "cancel all" — callers are
        # expected to fetch open orders first and cancel by ID. For this phase we
        # implement a stub that returns the count from the response.
        action = {
            "type": "cancel",
            "cancels": [],
        }
        if symbol is not None:
            action["asset"] = self._meta.get(symbol).asset_id

        signature = self._sign_action(action, nonce)
        payload = {
            "action": action,
            "nonce": nonce,
            "signature": signature,
            "vaultAddress": None,
        }

        try:
            response = self._post(self._exchange_url, payload)
        except (RetryableError, RejectError):
            return 0

        statuses = response.get("response", {}).get("data", {}).get("statuses", [])
        return len([s for s in statuses if s == "success"])

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _sign_action(self, action: dict[str, Any], nonce: int) -> dict[str, str]:
        """Sign action + nonce and return {r, s, v} signature dict.

        Uses a canonical JSON hash of (action, nonce) signed with eth_account.
        Hyperliquid uses an EIP-712-like scheme; for testnet this simplified
        signing is sufficient to exercise the client code path.
        """
        message_str = json.dumps({"action": action, "nonce": nonce}, sort_keys=True)
        message = encode_defunct(text=message_str)
        signed = self._account.sign_message(message)
        return {
            "r": hex(signed.r),
            "s": hex(signed.s),
            "v": signed.v,
        }

    def _post(self, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        """HTTP POST with 10s timeout.

        Raises:
            RetryableError: on 5xx responses.
            RejectError: on 4xx responses.
        """
        response = requests.post(endpoint, json=payload, timeout=10)
        if response.status_code >= 500:
            raise RetryableError(
                f"Server error {response.status_code}: {response.text[:200]}"
            )
        if response.status_code >= 400:
            raise RejectError(
                f"Client error {response.status_code}: {response.text[:200]}"
            )
        return response.json()

    @staticmethod
    def _order_type_payload(
        order_type: str,
        trigger_px: float | None,
        tpsl: Literal["sl", "tp"] | None,
        is_market: bool,
    ) -> dict[str, Any]:
        """Trigger encoding when ``tpsl`` is set, else the plain limit/IOC encoding."""
        if tpsl is not None:
            return HLExchangeClient._encode_trigger_order_type(trigger_px, tpsl, is_market)
        return HLExchangeClient._encode_order_type(order_type)

    @staticmethod
    def _encode_order_type(order_type: str) -> dict[str, Any]:
        """Encode order type into the HL API format."""
        if order_type == "Market":
            return {"limit": {"tif": "Ioc"}}
        if order_type == "PostOnly":
            # Add-Liquidity-Only: rejected by the exchange if it would cross immediately.
            # The executor must treat a rejected entry as no-fill, not an error.
            return {"limit": {"tif": "Alo"}}
        # Default: GTC limit
        return {"limit": {"tif": "Gtc"}}

    @staticmethod
    def _encode_trigger_order_type(
        trigger_px: float | None,
        tpsl: Literal["sl", "tp"],
        is_market: bool,
    ) -> dict[str, Any]:
        """Encode an HL trigger (stop / take-profit) order type (SPEC-009 S8.1).

        Wire format verified against hyperliquid-python-sdk (examples/basic_tpsl.py):
            {"trigger": {"triggerPx": "<px>", "isMarket": <bool>, "tpsl": "sl"|"tp"}}
        ``isMarket=True`` = stop-MARKET (get OUT, not a better price). For protective
        exits the caller always sets ``reduce_only=True``.
        """
        return {
            "trigger": {
                "triggerPx": str(trigger_px),
                "isMarket": is_market,
                "tpsl": tpsl,
            }
        }

    @staticmethod
    def _parse_order_response(
        response: dict[str, Any],
        symbol: str,
        side: Side,
        price: float,
        size: float,
        nonce: int,
    ) -> OrderAck:
        """Parse exchange response into an OrderAck domain event."""
        now_ms = int(time.time() * 1000)
        statuses = (
            response.get("response", {}).get("data", {}).get("statuses", [{}])
        )
        first = statuses[0] if statuses else {}

        if "error" in first:
            return OrderAck(
                exchange_ts=now_ms,
                market=symbol,
                order_id="",
                side=side,
                price=price,
                qty=size,
                status="rejected",
                error=first["error"],
            )

        # Resting order
        if "resting" in first:
            oid = str(first["resting"].get("oid", nonce))
            return OrderAck(
                exchange_ts=now_ms,
                market=symbol,
                order_id=oid,
                side=side,
                price=price,
                qty=size,
                status="open",
                error=None,
            )

        # Filled
        if "filled" in first:
            oid = str(first["filled"].get("oid", nonce))
            return OrderAck(
                exchange_ts=now_ms,
                market=symbol,
                order_id=oid,
                side=side,
                price=price,
                qty=size,
                status="filled",
                error=None,
            )

        # Unknown / empty
        return OrderAck(
            exchange_ts=now_ms,
            market=symbol,
            order_id=str(nonce),
            side=side,
            price=price,
            qty=size,
            status="open",
            error=None,
        )
