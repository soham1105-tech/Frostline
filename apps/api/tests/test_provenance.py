"""TDD tests for strict separation of live, verified, estimated, and synthetic data."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from frostline.core.provenance import DataProvenance, ProvenanceMetadata


def test_provenance_enum_contains_exact_four_canonical_classes() -> None:
    assert {p.value for p in DataProvenance} == {
        "live",
        "verified",
        "estimated",
        "synthetic",
    }


def test_provenance_metadata_rejects_unknown_class() -> None:
    with pytest.raises(ValidationError):
        ProvenanceMetadata(
            provenance="mock",  # type: ignore[arg-type]
            source="unit-test",
            recorded_at=datetime.now(UTC),
        )


def test_provenance_metadata_enforces_synthetic_flag_consistency() -> None:
    syn = ProvenanceMetadata(
        provenance=DataProvenance.SYNTHETIC,
        source="digital-twin-v1",
        recorded_at=datetime.now(UTC),
    )
    assert syn.is_simulated is True

    live = ProvenanceMetadata(
        provenance=DataProvenance.LIVE,
        source="open-meteo",
        recorded_at=datetime.now(UTC),
    )
    assert live.is_simulated is False

    with pytest.raises(ValidationError):
        ProvenanceMetadata(
            provenance=DataProvenance.LIVE,
            source="open-meteo",
            recorded_at=datetime.now(UTC),
            is_simulated=True,
        )
