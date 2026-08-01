"""Shared integration-test fixtures.

``_bypass_jwt`` used to live here as a verbatim copy of the one in
``tests/unit/conftest.py``. Both now defer to the single owner in the root
``tests/conftest.py``, which also covers ``tests/e2e/`` — the tree that never
received a copy and went red unnoticed (audit 2026-08-01).
"""
