"""Allocator package — pure domain types for the M3 deterministic allocator.

No I/O, no Redis, no agent loop. Those arrive in m3-1 (HLAllocatorAgent).
"""

from allocator.config import AllocationConfig
from allocator.families import DEFAULT_FAMILIES, resolve_families

__all__ = [
    "AllocationConfig",
    "DEFAULT_FAMILIES",
    "resolve_families",
]
