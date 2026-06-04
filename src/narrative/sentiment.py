"""LLM sentiment analysis via OpenRouter (SPEC-005 FR-02).

Calls OpenRouterWrapper.complete(task_type="sentiment") to classify
directional bias for a market. Returns NarrativeSignal with:
- bias: YES/NO/NEUTRAL
- confidence: [0.0, 1.0]
- source: "llm" or "fallback"

On any failure (timeout, fallback, parse error): returns NEUTRAL with confidence 0.0.
"""

import logging
import re
import time

from contracts.narrative_signal import (
    NarrativeSignal,
    BIAS_YES,
    BIAS_NO,
    BIAS_NEUTRAL,
    SOURCE_LLM,
    SOURCE_FALLBACK,
)
from config.schema import NarrativeAgentConfig
from openrouter.wrapper import OpenRouterWrapper
from utils.time import now_timestamp, elapsed_ms

logger = logging.getLogger("polyscalper.narrative.sentiment")

_SYSTEM_PROMPT = (
    "You are a binary market sentiment classifier. Given market context, "
    "output exactly one line in the format: BIAS:YES|NO|NEUTRAL CONFIDENCE:0.XX\n"
    "Example: BIAS:YES CONFIDENCE:0.72\n"
    "Rules:\n"
    "- YES means odds likely to increase (bullish for the event)\n"
    "- NO means odds likely to decrease (bearish for the event)\n"
    "- NEUTRAL means no clear directional signal\n"
    "- Confidence is your certainty in [0.0, 1.0]\n"
    "- If unsure, output NEUTRAL with low confidence\n"
    "- Do NOT explain. One line only."
)


def _build_user_prompt(market_id: str, market_context: dict) -> str:
    """Build the user prompt from market context."""
    odds = market_context.get("odds", "unknown")
    price_trend = market_context.get("price_trend", "unknown")
    liquidity = market_context.get("liquidity_usd", "unknown")
    return (
        f"Market: {market_id}\n"
        f"Current odds: {odds}\n"
        f"Recent price trend: {price_trend}\n"
        f"Liquidity: ${liquidity}\n"
        f"What is the directional bias?"
    )


def _parse_llm_response(response: str) -> tuple[str, float]:
    """Parse LLM response into (bias, confidence).

    Expected format: BIAS:YES|NO|NEUTRAL CONFIDENCE:0.XX
    Returns (NEUTRAL, 0.0) on parse failure.
    """
    if not response:
        return BIAS_NEUTRAL, 0.0

    text = response.strip().upper()

    # Extract bias
    bias_match = re.search(r"BIAS:\s*(YES|NO|NEUTRAL)", text)
    bias = bias_match.group(1) if bias_match else BIAS_NEUTRAL

    # Extract confidence
    conf_match = re.search(r"CONFIDENCE:\s*([\d.]+)", text)
    if conf_match:
        try:
            confidence = float(conf_match.group(1))
            confidence = max(0.0, min(1.0, confidence))
        except ValueError:
            confidence = 0.0
    else:
        confidence = 0.0

    return bias, confidence


def _neutral_signal(
    market_id: str,
    source: str,
    from_fallback: bool,
    summary: str = "",
    timestamp: float | None = None,
) -> NarrativeSignal:
    """Create a neutral/fallback signal.

    ``timestamp`` defaults to ``now_timestamp()`` for standalone callers (tests),
    but ``analyze_sentiment`` passes the single ``now`` it captured so the minted
    decision_id stays byte-reconstructable from ``signal.timestamp`` (Story 227).
    """
    return NarrativeSignal(
        market_id=market_id,
        bias=BIAS_NEUTRAL,
        confidence=0.0,
        timestamp=now_timestamp() if timestamp is None else timestamp,
        source=source,
        from_fallback=from_fallback,
        summary=summary,
    )


def analyze_sentiment(
    market_id: str,
    market_context: dict,
    wrapper: OpenRouterWrapper,
    config: NarrativeAgentConfig,
    *,
    decision_id: str | None = None,
) -> NarrativeSignal:
    """Analyze sentiment for a market via LLM.

    Returns NarrativeSignal. On any failure: NEUTRAL with confidence 0.0.
    Enforces max_analysis_latency_ms — returns neutral if over budget.

    Story 227 (additive): captures one ``now = now_timestamp()`` at the top,
    mints ``decision_id=f"narrative:{market_id}:{int(now*1000)}"`` (unless the
    caller passed one), emits the call record with it via ``wrapper.complete``,
    AND stamps that SAME ``now`` onto every returned ``NarrativeSignal.timestamp``
    so the id is byte-reconstructable from ``signal.timestamp`` at settlement.
    """
    start = time.time()
    now = now_timestamp()
    if decision_id is None:
        decision_id = f"narrative:{market_id}:{int(now * 1000)}"

    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_prompt(market_id, market_context)},
    ]

    content, cost_usd, from_fallback = wrapper.complete(
        task_type="sentiment",
        messages=messages,
        max_tokens=config.sentiment_max_tokens,
        temperature=config.sentiment_temperature,
        decision_id=decision_id,
        feature="narrative",
    )

    # Check latency budget (NFR-01)
    elapsed = elapsed_ms(start)
    if elapsed > config.max_analysis_latency_ms:
        logger.warning(
            "Sentiment analysis for %s took %.0fms (budget %dms) — returning neutral",
            market_id, elapsed, config.max_analysis_latency_ms,
        )
        return _neutral_signal(
            market_id, SOURCE_FALLBACK, True, f"latency {elapsed:.0f}ms", timestamp=now
        )

    # Fallback path (AC-03)
    if from_fallback or content is None:
        logger.info("Sentiment fallback for %s (from_fallback=%s)", market_id, from_fallback)
        return _neutral_signal(
            market_id, SOURCE_FALLBACK, True, "openrouter_fallback", timestamp=now
        )

    # Parse LLM response
    bias, confidence = _parse_llm_response(content)
    logger.info(
        "Sentiment for %s: bias=%s confidence=%.2f cost=%.6f",
        market_id, bias, confidence, cost_usd,
    )

    return NarrativeSignal(
        market_id=market_id,
        bias=bias,
        confidence=confidence,
        timestamp=now,
        source=SOURCE_LLM,
        from_fallback=False,
        summary=content.strip()[:200] if content else "",
    )
