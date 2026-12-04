"""Exercise the offline CLI with official-style synthetic bills and a temporary store."""
import csv
import json
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from app.billing.service import CaseEntitlementService
from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
from app.db.session import SessionStore


ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-12-04"
TIME = f"{DAY} 00:00:00"
WECHAT_EMPTY = '{"code":"NO_STATEMENT_EXIST","message":"请求的账单文件不存在"}'
WX_HEADER = (
    "交易时间,微信订单号,商户订单号,交易状态,货币种类,应结订单金额,微信退款单号,"
    "商户退款单号,退款金额,退款状态,订单金额,申请退款金额"
)
ALI_HEADER = (
    "支付宝交易号,商户订单号,业务类型,商品名称,创建时间,完成时间,订单金额（元）,商家实收（元）,退款批次号/请求号"
)


class OfflineChannelBillTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "case #test.sqlite"
        self.now = datetime(2026, 12, 3, 16, tzinfo=UTC)
        self.store = SessionStore(self.db, now=lambda: self.now)
        self.store.initialize()
        self.service = CaseEntitlementService(self.store, now=lambda: self.now)

    def order(self, trade, channel="wechat", *, captured=True, refunded=False):
        order = self.service.create_order(
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID, session_id=self.store.create_session().id,
            idempotency_key=trade, amount_fen=1990, provider_channel=channel,
        )
        order_id = order["order_id"]
        if captured:
            self.service.capture_payment_and_grant(
                order_id=order_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID, amount_fen=1990,
                provider_channel=channel, provider_trade_no=trade,
            )
        if refunded:
            self.service.record_refund_and_revoke(
                order_id=order_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID, idempotency_key=UUID(order_id).hex,
            )
        return order_id

    def wx_row(self, trade, order, *, refund=None, amount="19.90", status="SUCCESS", currency="CNY"):
        if refund:
            return [TIME, trade, UUID(order).hex, "REFUND", currency, "0.00", f"wx-{refund}",
                    refund, "17.90", status, "0.00", amount]
        return [TIME, trade, UUID(order).hex, "SUCCESS", currency, "17.90", "0", "0", "0.00", "", amount, "0.00"]

    def bill(self, channel, rows):
        path = self.root / "trade.csv"
        wechat = channel == "wechat"
        with path.open("w", encoding="utf-8-sig" if wechat else "gb18030", newline="") as handle:
            writer = csv.writer(handle)
            if not wechat:
                writer.writerow(["#支付宝业务明细查询"])
                writer.writerow(["#账号：synthetic"])
            writer.writerow((WX_HEADER if wechat else ALI_HEADER).split(","))
            for row in rows:
                writer.writerow([f"`{cell}" for cell in row] if wechat else row)
            if wechat:
                writer.writerow(["总交易单数", "订单总金额"])
                writer.writerow([f"`{len(rows)}", "`0.00"])
            else:
                writer.writerow(["#业务明细列表结束"])
        return path

    def cli(self, channel, path, *source):
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "scripts.reconcile_channel_bills", "--channel", channel,
             "--day", DAY, "--bill", str(path), *(source or ("--sqlite", str(self.db)))],
            cwd=ROOT, capture_output=True, encoding="utf-8",
        )

    def report(self, channel, rows, status=0, *source):
        run = self.cli(channel, self.bill(channel, rows), *source)
        self.assertEqual(run.returncode, status, run.stderr)
        return json.loads(run.stdout)

    def test_wechat_collects_both_directions_and_preserves_snapshot(self):
        pending = self.order("pending", captured=False)
        absent = self.order("absent")
        wrong = self.order("wrong")
        refunded = self.order("refunded", refunded=True)
        refund_key = UUID(refunded).hex
        with closing(sqlite3.connect(self.db)) as connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        before = self.db.read_bytes()
        rows = [self.wx_row("pending", pending), self.wx_row("wrong", wrong, amount="19.91"),
                self.wx_row("wrong", wrong, amount="19.91"),
                self.wx_row("refunded", refunded),
                self.wx_row("refunded", refunded, refund=refund_key, amount="19.89")]
        report = self.report("wechat", rows, 1)
        findings = report["differences"]
        self.assertEqual({(d["code"], d["order_id"]) for d in findings}, {
            ("possible_missed_callback", pending), ("missing_channel_payment", absent),
            ("amount_mismatch", wrong), ("duplicate_bill_record", wrong), ("amount_mismatch", refunded),
        })
        self.assertTrue(all(d.get("bill_line") or d.get("entry_id") for d in findings))
        self.assertEqual(before, self.db.read_bytes())

    def test_wechat_historical_capture_and_later_refund_match_by_identity(self):
        self.now = datetime(2026, 12, 2, 10, tzinfo=UTC)
        order_id = self.order("refunded")
        refund_key = UUID(order_id).hex
        self.now = datetime(2026, 12, 5, 4, tzinfo=UTC)
        self.service.record_refund_and_revoke(
            order_id=order_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID, idempotency_key=refund_key,
        )
        row = self.wx_row("refunded", order_id, refund=refund_key)
        self.assertEqual(self.report("wechat", [row])["differences"], [])
        row[9] = "PROCESSING"
        self.assertEqual(self.report("wechat", [row], 1)["differences"][0]["code"], "refund_status_unconfirmed")

    def test_alipay_gbk_quoted_rows_and_refund_batch(self):
        channel = "alipay"
        trade = "2026120422000012345678000001"
        order = self.order(trade, channel, refunded=True)
        self.order("unrelated-channel")
        rows = [
            [trade + "\t", order + "\t", "交易", '商品,含"引号"\n第二行', "2026-12-03 23:58:00",
             TIME, "19.90", "17.90", ""],
            [trade, order, "退款", "测试", TIME, TIME, "-19.90", "-17.90", UUID(order).hex],
        ]
        self.assertEqual(self.report(channel, rows)["differences"], [])
        rows[1][-1] = "another-refund"
        self.assertEqual({d["code"] for d in self.report(channel, rows, 1)["differences"]},
                         {"refund_id_mismatch", "missing_channel_refund"})

    def test_alipay_provider_refund_has_manual_review_when_unique(self):
        from scripts.reconcile_channel_bills import SNAPSHOT_SQL

        trade = "2026120422000012345678000001"
        order = self.order(trade, "alipay", refunded=True)
        snapshot = self.root / "snapshot.csv"
        with closing(sqlite3.connect(self.db)) as connection, snapshot.open(
            "w", newline="", encoding="utf-8"
        ) as output:
            connection.row_factory = sqlite3.Row
            records = connection.execute(SNAPSHOT_SQL)
            fields = [column[0] for column in records.description]
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            for record in records:
                entry = dict(record)
                if entry["entry_type"] == "refund_issued":
                    entry["idempotency_key"] = f"refund:provider:{order}"
                writer.writerow(entry)

        payment = [trade, order, "交易", "测试", TIME, TIME, "19.90", "17.90", ""]
        refund = [trade, order, "退款", "测试", TIME, TIME, "-19.90", "-17.90", "channel-batch"]
        source = ("--site-csv", str(snapshot))
        findings = self.report("alipay", [payment, refund], 1, *source)["differences"]
        self.assertEqual([row["code"] for row in findings], ["refund_batch_unconfirmed"])
        self.assertEqual(findings[0]["merchant_refund_no"], "channel-batch")
        self.assertEqual(findings[0]["ledger_refund_no"], f"provider:{order}")

        for other_refunds in (
            [refund, refund],
            [refund, [*refund[:-3], "-1.00", "-1.00", "partial-batch"]],
            [[*refund[:-3], "-1.00", "-1.00", "partial-batch"]],
            [[trade, "", *refund[2:]]],
            [[trade, order, *refund[2:-1], ""]],
            [["different-trade", *refund[1:]]],
        ):
            with self.subTest(refunds=other_refunds):
                findings = self.report("alipay", [payment, *other_refunds], 1, *source)["differences"]
                codes = {row["code"] for row in findings}
                self.assertIn("missing_channel_refund", codes)
                self.assertNotIn("refund_batch_unconfirmed", codes)
                if other_refunds == [refund, refund]:
                    self.assertIn("duplicate_bill_record", codes)

    def test_conflicting_identity_and_channel_are_reported(self):
        first = self.order("first")
        second = self.order("second")
        foreign = self.order("ali", "alipay")
        rows = [self.wx_row("second", first), self.wx_row("some-wechat-trade", foreign)]
        findings = self.report("wechat", rows, 1)["differences"]
        self.assertEqual({(d["code"], d["order_id"]) for d in findings}, {
            ("identity_conflict", first), ("channel_mismatch", foreign),
            ("missing_channel_payment", first), ("missing_channel_payment", second),
        })

    def test_trade_only_match_and_unknown_order(self):
        existing = self.order("existing")
        row = self.wx_row("existing", existing)
        row[2] = ""
        unknown = "12345678-1234-4234-8234-123456789012"
        findings = self.report("wechat", [row, self.wx_row("unknown", unknown)], 1)["differences"]
        self.assertEqual([(d["code"], d["order_id"]) for d in findings], [("missing_site_order", unknown)])

    def test_rejects_truncation_wrong_day_and_invalid_money(self):
        order = self.order("existing")
        row = self.wx_row("existing", order)
        path = self.bill("wechat", [row])
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        path.write_text("\n".join(lines[:-1]), encoding="utf-8")
        run = self.cli("wechat", path)
        self.assertEqual(run.returncode, 2)
        self.assertIn("文件未完整结束", run.stderr)
        row[0] = "2026-12-05 00:00:00"
        run = self.cli("wechat", self.bill("wechat", [row]))
        self.assertEqual(run.returncode, 2)
        self.assertIn("业务时间超出指定账单期间", run.stderr)
        row[0], row[-2] = TIME, "19.901"
        run = self.cli("wechat", self.bill("wechat", [row]))
        self.assertEqual(run.returncode, 2)
        self.assertIn("最多两位小数", run.stderr)

    def test_refund_missing_in_each_direction_and_multiple_batches(self):
        self.now = datetime(2026, 12, 3, 15, 59, 59, tzinfo=UTC)
        only_site = self.order("only-site")
        only_channel = self.order("only-channel")
        self.now = datetime(2026, 12, 3, 16, tzinfo=UTC)
        self.service.record_refund_and_revoke(
            order_id=only_site, owner_id=LOCAL_DEVELOPMENT_OWNER_ID, idempotency_key=UUID(only_site).hex,
        )
        partial = self.wx_row("only-channel", only_channel, refund="partial-one", amount="2.00")
        another = self.wx_row("only-channel", only_channel, refund="partial-two", amount="1.00")
        findings = self.report("wechat", [partial, another, another], 1)["differences"]
        self.assertEqual([d["code"] for d in findings], [
            "missing_site_refund", "missing_site_refund", "duplicate_bill_record", "missing_site_refund",
            "missing_channel_refund",
        ])
        self.assertEqual(findings[-1]["ledger_refund_no"], UUID(only_site).hex)

    def test_rejects_payment_only_bill(self):
        path = self.root / "success-only.csv"
        path.write_text("交易时间,微信订单号,商户订单号,交易状态,货币种类,订单金额\n"
                        "总交易单数,订单总金额\n`0,`0.00\n", encoding="utf-8")
        run = self.cli("wechat", path)
        self.assertEqual(run.returncode, 2)
        self.assertIn("微信 ALL", run.stderr)

    def test_wechat_confirmed_no_statement_still_checks_site_ledger(self):
        path = self.root / "response.json"
        path.write_text(WECHAT_EMPTY, encoding="utf-8")
        options = ("--sqlite", str(self.db), "--wechat-all-empty-merchant", "1900000001")

        run = self.cli("wechat", path, *options)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["difference_count"], 0)

        order = self.order("absent-from-no-statement")
        run = self.cli("wechat", path, *options)
        self.assertEqual(run.returncode, 1, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["bill_records"], 0)
        self.assertEqual(report["wechat_empty_bill"], {"merchant_no": "1900000001", "bill_type": "ALL"})
        self.assertEqual([(d["code"], d["order_id"]) for d in report["differences"]],
                         [("missing_channel_payment", order)])

    def test_wechat_no_statement_rejects_unconfirmed_scope_and_bad_response(self):
        path = self.root / "response.json"
        source = ("--sqlite", str(self.db))
        confirmed = (*source, "--wechat-all-empty-merchant", "1900000001")
        path.write_text(WECHAT_EMPTY, encoding="utf-8")
        for channel, options in (
            ("wechat", source),
            ("alipay", confirmed),
            ("wechat", (*confirmed, "--through", "2026-12-05")),
            ("wechat", (*source, "--wechat-all-empty-merchant", "unknown")),
        ):
            with self.subTest(channel=channel, options=options):
                run = self.cli(channel, path, *options)
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertEqual(run.stdout, "")

        for response in (
            '{"code":"STATEMENT_CREATING","message":"账单生成中"}',
            '{"code":"SIGN_ERROR","message":"签名验证失败"}',
            '{"code":"NO_STATEMENT_EXIST","message":',
            '{"code":"NO_STATEMENT_EXIST"}',
            '{"code":"STATEMENT_CREATING",' + WECHAT_EMPTY[1:],
        ):
            with self.subTest(response=response):
                path.write_text(response, encoding="utf-8")
                run = self.cli("wechat", path, *confirmed)
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertEqual(run.stdout, "")
                self.assertIn("微信", run.stderr)

    def test_wechat_reversals_do_not_interrupt_other_payments_and_refunds(self):
        captured = self.order("captured")
        refunded = self.order("refunded", refunded=True)
        revoked = self.order("revoked", refunded=True)
        unknown = "12345678-1234-4234-8234-123456789012"
        unrelated_reversal = self.wx_row("unrelated", unknown, refund="0", amount="9.90", status="")
        unrelated_reversal[3], unrelated_reversal[6] = "REVOKED", "0"
        matched_reversal = self.wx_row("revoked", revoked, refund=UUID(revoked).hex, amount="18.90")
        matched_reversal[3] = "REVOKED"

        findings = self.report("wechat", [
            unrelated_reversal,
            self.wx_row("captured", captured, amount="19.91"),
            self.wx_row("refunded", refunded),
            self.wx_row("refunded", refunded, refund=UUID(refunded).hex, amount="19.92"),
            self.wx_row("revoked", revoked),
            matched_reversal,
        ], 1)["differences"]
        self.assertEqual({(d["code"], d["order_id"]) for d in findings}, {
            ("refund_status_unconfirmed", unknown), ("missing_site_order", unknown),
            ("amount_mismatch", captured), ("amount_mismatch", refunded),
            ("unexpected_wechat_reversal", revoked), ("amount_mismatch", revoked),
        })
        for finding in (d for d in findings if d["order_id"] in (unknown, revoked)):
            self.assertEqual(finding["bill_trade_status"], "REVOKED")
            self.assertEqual(finding["kind"], "refund_issued")
            self.assertEqual(finding["bill_amount_fen"], -990 if finding["order_id"] == unknown else -1890)
        reversal = next(d for d in findings if d["code"] == "unexpected_wechat_reversal")
        self.assertEqual(reversal["merchant_refund_no"], UUID(revoked).hex)
        self.assertEqual(reversal["provider_refund_no"], f"wx-{UUID(revoked).hex}")

    def test_site_csv_uses_same_projection_as_sqlite(self):
        from scripts.reconcile_channel_bills import SNAPSHOT_SQL

        order = self.order("wx")
        dump = self.root / "snapshot.csv"
        with closing(sqlite3.connect(self.db)) as connection, dump.open("w", newline="", encoding="utf-8") as output:
            records = connection.execute(SNAPSHOT_SQL)
            writer = csv.writer(output)
            writer.writerow([column[0] for column in records.description])
            writer.writerows(records)
        rows = [self.wx_row("wx", order)]
        self.assertEqual(self.report("wechat", rows), self.report("wechat", rows, 0, "--site-csv", str(dump)))
