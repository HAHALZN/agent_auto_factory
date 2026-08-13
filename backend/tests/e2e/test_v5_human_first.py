import os

import pytest

from backend.scripts.v5_smoke import run


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_human_first_v5_cutover_journey_against_live_compose() -> None:
    result = await run(
        os.environ.get("CONTROL_API_BASE_URL", "http://127.0.0.1:18106")
    )
    assert result.status == "COMPLETED"
    assert result.revision_loops == 1
    assert result.gate_decisions == 1
    assert result.checkpoints == 2
    assert result.worker_invocations == 0
