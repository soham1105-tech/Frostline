"""Strict data provenance contract separating live, verified, estimated, and synthetic data."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class DataProvenance(StrEnum):
    LIVE = "live"
    VERIFIED = "verified"
    ESTIMATED = "estimated"
    SYNTHETIC = "synthetic"


class ProvenanceMetadata(BaseModel):
    provenance: DataProvenance
    source: str = Field(min_length=1, max_length=255)
    recorded_at: datetime
    is_simulated: bool | None = None
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def enforce_simulation_flag(self) -> ProvenanceMetadata:
        expected_simulated = self.provenance == DataProvenance.SYNTHETIC
        if self.is_simulated is None:
            self.is_simulated = expected_simulated
        elif self.is_simulated != expected_simulated:
            raise ValueError(
                "is_simulated must be True if and only if provenance is 'synthetic'."
            )
        return self
