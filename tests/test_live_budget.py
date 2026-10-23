"""No network: exercise the actual spending boundary with an injected transport."""
import asyncio
import json

import httpx
import pytest

from scripts.live_budget import BudgetExceeded, BudgetedTransport, LiveBudget


def request(client):
    return client.post("https://api.deepseek.com/chat/completions", json={
        "model": "deepseek-flash", "thinking": {"type": "disabled"},
        "messages": [{"role": "user", "content": "synthetic"}],
    })


def test_budget_blocks_before_transport_is_called(tmp_path):
    calls = []
    async def exercise():
        budget = LiveBudget(tmp_path / "budget.db", limit_rmb="0.001")
        inner = httpx.MockTransport(lambda req: calls.append(req))
        async with httpx.AsyncClient(transport=BudgetedTransport(budget, inner=inner)) as client:
            with pytest.raises(BudgetExceeded):
                await request(client)
    asyncio.run(exercise())
    assert calls == []


def test_usage_is_priced_at_peak_and_output_is_bounded(tmp_path):
    bodies = []
    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json={"usage": {"prompt_tokens": 1000, "completion_tokens": 100}})
    async def exercise():
        budget = LiveBudget(tmp_path / "budget.db")
        async with httpx.AsyncClient(transport=BudgetedTransport(budget, inner=httpx.MockTransport(handler))) as client:
            await request(client)
        assert budget.summary()["charged_or_reserved_rmb"] == "0.002800"
        assert budget.summary()["pending_or_uncertain_calls"] == 0
    asyncio.run(exercise())
    assert bodies[0]["max_tokens"] == 3072
    assert bodies[0]["thinking"] == {"type": "disabled"}


@pytest.mark.parametrize("failure", ["missing_usage", "network"])
def test_unknown_charge_keeps_reservation_across_reruns(tmp_path, failure):
    calls = []
    def handler(req):
        calls.append(req)
        if failure == "network":
            raise httpx.ReadTimeout("secret-sentinel")
        return httpx.Response(503, json={"error": "unavailable"})
    async def exercise():
        path = tmp_path / "budget.db"
        budget = LiveBudget(path, limit_rmb="0.06")
        async with httpx.AsyncClient(transport=BudgetedTransport(budget, inner=httpx.MockTransport(handler))) as client:
            if failure == "network":
                with pytest.raises(httpx.ReadTimeout):
                    await request(client)
            else:
                await request(client)
        resumed = LiveBudget(path, limit_rmb="1")
        async with httpx.AsyncClient(transport=BudgetedTransport(resumed, inner=httpx.MockTransport(handler))) as client:
            with pytest.raises(BudgetExceeded):
                await request(client)
        assert resumed.summary()["pending_or_uncertain_calls"] == 1
    asyncio.run(exercise())
    assert len(calls) == 1


@pytest.mark.parametrize("limit", ["1.01", "0", "-1", "NaN", "Infinity"])
def test_limit_cannot_exceed_one_rmb_or_be_nonfinite(tmp_path, limit):
    with pytest.raises(ValueError):
        LiveBudget(tmp_path / "budget.db", limit_rmb=limit)


@pytest.mark.parametrize("change", [
    {"model": "deepseek-v4-pro"}, {"thinking": {"type": "enabled"}},
    {"tools": []}, {"n": 2},
    {"messages": [{"role": "user", "content": [{"type": "image_url"}]}]},
])
def test_unpriced_request_types_never_reach_transport(tmp_path, change):
    calls = []
    async def exercise():
        budget = LiveBudget(tmp_path / "budget.db")
        async with httpx.AsyncClient(transport=BudgetedTransport(budget, inner=httpx.MockTransport(lambda req: calls.append(req)))) as client:
            payload = {"model": "deepseek-flash", "thinking": {"type": "disabled"},
                       "messages": [{"role": "user", "content": "synthetic"}], **change}
            with pytest.raises(ValueError):
                await client.post("https://api.deepseek.com/chat/completions", json=payload)
    asyncio.run(exercise())
    assert calls == []


def test_carrying_prior_usage_is_idempotent(tmp_path):
    budget = LiveBudget(tmp_path / "budget.db")
    for _ in range(2):
        budget.record_prior_usage("earlier-smoke", input_tokens=23311, output_tokens=1926)
    assert budget.summary()["charged_or_reserved_rmb"] == "0.062030"


def test_negative_prior_usage_cannot_create_spending_credit(tmp_path):
    budget = LiveBudget(tmp_path / "budget.db")
    with pytest.raises(ValueError):
        budget.record_prior_usage("bad-import", input_tokens=-1, output_tokens=0)
    assert budget.summary()["charged_or_reserved_rmb"] == "0.000000"


def test_material_smoke_defaults_to_no_settings_or_provider(monkeypatch, capsys):
    from scripts import smoke_material_followups as smoke
    def forbidden(*args, **kwargs):
        raise AssertionError("dry run must not load credentials or call the network")
    monkeypatch.setattr(smoke, "Settings", forbidden)
    monkeypatch.setattr(smoke, "DeepSeekProvider", forbidden)
    monkeypatch.setattr(smoke, "LiveBudget", forbidden)
    assert smoke.main([]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "dry-run"


def test_openrouter_smoke_defaults_to_no_credentials_or_network(monkeypatch, capsys):
    from scripts import smoke_openrouter as smoke
    def forbidden(*args, **kwargs):
        raise AssertionError("dry run must not load credentials or call the network")
    monkeypatch.setattr(smoke, "Settings", forbidden)
    monkeypatch.setattr(smoke.httpx, "Client", forbidden)
    monkeypatch.setattr(smoke.getpass, "getpass", forbidden)
    assert smoke.main([]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == {"mode": "dry-run", "model": "xingchen-agi/xing4.0-29b-a4b:free", "scenario_count": 10}


def test_openrouter_smoke_can_select_only_reviewed_free_chat_models(monkeypatch, capsys):
    from scripts import smoke_openrouter as smoke
    monkeypatch.setattr(smoke.getpass, "getpass", lambda *args: pytest.fail("must not load a key in dry run"))
    assert smoke.main(["--model", "recursive/flint-v1.0:free"]) == 0
    assert json.loads(capsys.readouterr().out)["model"] == "recursive/flint-v1.0:free"
    with pytest.raises(SystemExit) as error:
        smoke.main(["--live", "--model", "a-paid-model"])
    assert error.value.code == 2
