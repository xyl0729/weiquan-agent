"""Persistent, pre-request CNY budget for opt-in synthetic Flash tests.

Prices verified 2026-10-23: https://api-docs.deepseek.com/zh-cn/quick_start/pricing/
All input is charged as peak cache-miss (2 CNY/M), output as peak (8 CNY/M).
Text-only requests reserve twice their UTF-8 payload size plus 8192 framing tokens,
and the full output limit. Failed/unknown calls keep that entire reservation.
This deliberately overcounts; it is not the provider's account billing statement.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import httpx


class BudgetExceeded(RuntimeError):
    category = "live_budget_exceeded"


class LiveBudget:
    def __init__(self, path: Path, *, limit_rmb: str = "1"):
        limit = Decimal(limit_rmb)
        if not limit.is_finite() or not 0 < limit <= 1:
            raise ValueError("Live test budget must be between 0 and 1 CNY")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        cap = int(limit * 1_000_000)
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS limits (id INTEGER PRIMARY KEY CHECK(id=1), cap_micro INTEGER NOT NULL, blocked INTEGER NOT NULL DEFAULT 0)")
            db.execute("CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, prior_key TEXT UNIQUE, phase TEXT NOT NULL, input_bound INTEGER NOT NULL, output_bound INTEGER NOT NULL, charged_micro INTEGER NOT NULL, input_tokens INTEGER, output_tokens INTEGER)")
            db.execute("INSERT OR IGNORE INTO limits(id,cap_micro) VALUES(1,?)", (cap,))
            # A later invocation can tighten, never silently raise an existing cap.
            db.execute("UPDATE limits SET cap_micro=MIN(cap_micro,?) WHERE id=1", (cap,))

    def _connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def _reserve(self, input_bound: int, output_bound: int, prior_key=None):
        if any(type(value) is not int or value < 0 for value in (input_bound, output_bound)):
            raise ValueError("Token reservations must be nonnegative integers")
        charge = input_bound * 2 + output_bound * 8  # integer micro-CNY
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if prior_key is not None and db.execute("SELECT 1 FROM calls WHERE prior_key=?", (prior_key,)).fetchone():
                return None
            cap, blocked = db.execute("SELECT cap_micro,blocked FROM limits WHERE id=1").fetchone()
            spent = db.execute("SELECT COALESCE(SUM(charged_micro),0) FROM calls").fetchone()[0]
            if blocked or spent + charge > cap:
                raise BudgetExceeded("Live test spending limit reached before request")
            cursor = db.execute(
                "INSERT INTO calls(prior_key,phase,input_bound,output_bound,charged_micro) VALUES(?,?,?,?,?)",
                (prior_key, "prior" if prior_key else "reserved", input_bound, output_bound, charge),
            )
            return cursor.lastrowid

    def reserve(self, input_bound, output_bound):
        return self._reserve(input_bound, output_bound)

    def record_prior_usage(self, name, *, input_tokens, output_tokens):
        self._reserve(input_tokens, output_tokens, prior_key=name)

    def uncertain(self, call_id):
        with closing(self._connect()) as db, db:
            db.execute("UPDATE calls SET phase='uncertain' WHERE id=?", (call_id,))

    def settle(self, call_id, usage):
        if not isinstance(usage, dict):
            self.uncertain(call_id)
            return
        tokens = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
        if any(type(value) is not int or value < 0 for value in tokens):
            self.uncertain(call_id)
            return
        incoming, outgoing = tokens
        with closing(self._connect()) as db, db:
            input_bound, output_bound = db.execute("SELECT input_bound,output_bound FROM calls WHERE id=?", (call_id,)).fetchone()
            if incoming > input_bound or outgoing > output_bound:
                db.execute("UPDATE limits SET blocked=1 WHERE id=1")
                db.execute("UPDATE calls SET phase='uncertain',charged_micro=MAX(charged_micro,?) WHERE id=?", (incoming * 2 + outgoing * 8, call_id))
            else:
                db.execute("UPDATE calls SET phase='settled',charged_micro=?,input_tokens=?,output_tokens=? WHERE id=?", (incoming * 2 + outgoing * 8, incoming, outgoing, call_id))
        if incoming > input_bound or outgoing > output_bound:
            raise BudgetExceeded("Provider usage exceeded reserved limits; further calls blocked")

    def summary(self):
        with closing(self._connect()) as db:
            cap, blocked = db.execute("SELECT cap_micro,blocked FROM limits WHERE id=1").fetchone()
            rows = db.execute("SELECT phase,charged_micro,input_tokens,output_tokens FROM calls ORDER BY id").fetchall()
        return {
            "limit_rmb": f"{Decimal(cap) / 1_000_000:.6f}",
            "charged_or_reserved_rmb": f"{Decimal(sum(row[1] for row in rows)) / 1_000_000:.6f}",
            "pending_or_uncertain_calls": sum(row[0] in {"reserved", "uncertain"} for row in rows),
            "http_attempts": sum(row[0] != "prior" for row in rows),
            "blocked": bool(blocked),
            "pricing": "CNY peak: input cache-miss 2/M, output 8/M; no cache discount",
            "calls": [{"phase": row[0], "rmb_upper": f"{Decimal(row[1]) / 1_000_000:.6f}", "input_tokens": row[2], "output_tokens": row[3]} for row in rows],
        }


class BudgetedTransport(httpx.AsyncBaseTransport):
    def __init__(self, budget: LiveBudget, *, inner=None):
        self.budget = budget
        self.inner = inner if inner is not None else httpx.AsyncHTTPTransport(retries=0)

    async def handle_async_request(self, request):
        if request.method != "POST" or str(request.url) not in {
            "https://api.deepseek.com/chat/completions", "https://api.deepseek.com/v1/chat/completions",
        }:
            raise ValueError("Budgeted test transport only allows official text chat endpoint")
        payload = json.loads(request.content)
        allowed = {"model", "messages", "temperature", "response_format", "thinking", "max_tokens"}
        if (not isinstance(payload, dict) or set(payload) - allowed
            or payload.get("model") != "deepseek-flash"
            or payload.get("thinking") != {"type": "disabled"}):
            raise ValueError("Unpriced request type blocked before network")
        messages = payload.get("messages")
        if not isinstance(messages, list) or not messages or any(
            not isinstance(item, dict) or set(item) != {"role", "content"}
            or item.get("role") not in {"system", "user", "assistant"}
            or not isinstance(item.get("content"), str) for item in messages
        ):
            raise ValueError("Only plain text messages have a bounded test budget")
        maximum = payload.get("max_tokens", 3072)
        if type(maximum) is not int or maximum < 1:
            raise ValueError("Invalid output token bound")
        payload["max_tokens"] = min(maximum, 3072)
        wire = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        input_bound = len(wire) * 2 + 8192
        call_id = self.budget.reserve(input_bound, payload["max_tokens"])
        # Preserve auth in memory only; recompute Content-Length for the bounded body.
        headers = dict(request.headers)
        headers.pop("content-length", None)
        bounded = httpx.Request(request.method, request.url, headers=headers, content=wire, extensions=request.extensions)
        try:
            response = await self.inner.handle_async_request(bounded)
            await response.aread()
            try:
                usage = response.json().get("usage") if response.status_code == 200 else None
            except (ValueError, AttributeError):
                usage = None
            self.budget.settle(call_id, usage)
            return response
        except BaseException:
            self.budget.uncertain(call_id)
            raise

    async def aclose(self):
        await self.inner.aclose()
