"""Build-time V5 resolution persistence and public Gap projections."""

from control_api.v5_resolution.api import router
from control_api.v5_resolution.gap_repository import CapabilityGapRepository

__all__ = ["CapabilityGapRepository", "router"]
