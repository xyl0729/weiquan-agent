"""Live smoke tests must remain opt-in and cannot guess available free quota."""
import json

import pytest

from scripts import smoke_qianwen


@pytest.mark.parametrize("quota", [0, -1, 500001])
def test_invalid_quota_is_rejected_before_catalog_or_model_call(tmp_path, monkeypatch, quota):
    monkeypatch.setattr(smoke_qianwen.httpx, "Client", lambda **kwargs: pytest.fail("Network must not start"))
    with pytest.raises(ValueError, match="free quota"):
        smoke_qianwen.run_live("offline-fixture-key", tmp_path, free_quota_tokens=quota)


def test_dry_run_never_prompts_for_key_or_calls_network(monkeypatch, capsys):
    monkeypatch.setattr(smoke_qianwen.getpass, "getpass", lambda *a: pytest.fail("No prompt in dry run"))
    monkeypatch.setattr(smoke_qianwen.httpx, "Client", lambda **kwargs: pytest.fail("No network in dry run"))
    assert smoke_qianwen.main(["--model", "qwen3.8-27b"]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "dry-run"


def test_live_requires_quota_before_reading_credential(monkeypatch):
    monkeypatch.setattr(smoke_qianwen.getpass, "getpass", lambda *a: pytest.fail("Quota must be explicit first"))
    with pytest.raises(SystemExit) as exc:
        smoke_qianwen.main(["--live"])
    assert exc.value.code == 2
