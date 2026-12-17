import pytest

from app.main import app


@pytest.fixture(autouse=True)
def isolated_action_log(tmp_path):
    """Existing retrieval tests must start from the fixtures, even after live actions."""
    original = app.state.action_log_path
    app.state.action_log_path = tmp_path / "actions_log.jsonl"
    try:
        yield
    finally:
        app.state.action_log_path = original
