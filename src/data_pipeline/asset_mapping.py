"""Asset mapping utility — maps market slugs/questions to asset symbols."""

SLUG_TO_ASSET: dict[str, str] = {
    "btc": "btc",
    "bitcoin": "btc",
    "eth": "eth",
    "ethereum": "eth",
    "sol": "sol",
    "solana": "sol",
}


def slug_to_asset(slug: str, question: str = "") -> str | None:
    """Derive asset symbol from slug/question text. Returns 'btc', 'eth', 'sol', or None."""
    text = f"{slug} {question}".lower()
    for keyword, asset in SLUG_TO_ASSET.items():
        if keyword in text:
            return asset
    return None
