"""Pure exit-calculation primitives (no Redis, no contracts).

Holds MAE/MFE instrumentation (Story 01) and, in later stories, the stop and
target planners. Modules here take plain inputs and return plain dataclasses so
they stay trivially unit-testable and free of transport concerns.
"""
