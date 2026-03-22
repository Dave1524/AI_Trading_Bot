"""Redis Streams helpers — cursor math for inclusive XRANGE/XREAD lower bounds."""

from __future__ import annotations


def exclusive_stream_start(stream_id: str) -> str:
    """Lower bound for the next XRANGE read strictly after ``stream_id``.

    Redis XRANGE is inclusive on both ends. To skip the last consumed entry, bump
    the sequence component by one.

    ``\"0-0\"`` means nothing consumed yet — read from the beginning (inclusive).
    """
    if stream_id == "0-0":
        return "0-0"
    parts = stream_id.split("-")
    if len(parts) == 2:
        return f"{parts[0]}-{int(parts[1]) + 1}"
    return stream_id
