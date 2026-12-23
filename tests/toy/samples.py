"""The toy's module beside its top level that it names public: data for a test."""

from __future__ import annotations

__all__ = ["sample_values"]


def sample_values() -> list[float]:
    """Return values that ``calc mean`` averages to 3."""
    return [1.0, 2.0, 3.0, 6.0]
