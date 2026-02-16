"""NarrativeSignal contract — signal:narrative:{market_id} Hash fields.

Written by Narrative Detection agent (SPEC-005), read by Executor (SPEC-004).
Fusion weight starts at 0 until validated — Executor can ignore.
"""

from dataclasses import dataclass, field

# Valid bias values
BIAS_YES = "YES"
BIAS_NO = "NO"
BIAS_NEUTRAL = "NEUTRAL"
VALID_BIASES = {BIAS_YES, BIAS_NO, BIAS_NEUTRAL}

# Valid source values
SOURCE_LLM = "llm"
SOURCE_SEMANTIC = "semantic"
SOURCE_FALLBACK = "fallback"
VALID_SOURCES = {SOURCE_LLM, SOURCE_SEMANTIC, SOURCE_FALLBACK}


@dataclass
class NarrativeSignal:
    """Directional bias from narrative/sentiment analysis.

    Fields map 1:1 to Redis Hash fields in signal:narrative:{market_id}.
    """

    market_id: str
    bias: str                # YES | NO | NEUTRAL
    confidence: float        # [0.0, 1.0]
    timestamp: float         # epoch seconds
    source: str              # llm | semantic | fallback
    from_fallback: bool      # True if OpenRouter was unavailable
    summary: str = ""        # Brief reasoning (optional, for debugging)

    def __post_init__(self) -> None:
        if self.bias not in VALID_BIASES:
            raise ValueError(f"bias must be one of {VALID_BIASES}, got '{self.bias}'")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence must be [0.0, 1.0], got {self.confidence}")
        if self.source not in VALID_SOURCES:
            raise ValueError(f"source must be one of {VALID_SOURCES}, got '{self.source}'")

    def to_redis_hash(self) -> dict[str, str]:
        """Serialize to Redis Hash mapping (all values are strings)."""
        return {
            "market_id": self.market_id,
            "bias": self.bias,
            "confidence": str(self.confidence),
            "timestamp": str(self.timestamp),
            "source": self.source,
            "from_fallback": str(self.from_fallback),
            "summary": self.summary,
        }

    @classmethod
    def from_redis_hash(cls, data: dict[str, str]) -> "NarrativeSignal":
        """Deserialize from Redis Hash mapping."""
        return cls(
            market_id=data["market_id"],
            bias=data["bias"],
            confidence=float(data["confidence"]),
            timestamp=float(data["timestamp"]),
            source=data["source"],
            from_fallback=data["from_fallback"] == "True",
            summary=data.get("summary", ""),
        )
