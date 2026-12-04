"""离线核对渠道交易明细与本站订单、只追加账本。

示例（在仓库根目录运行）
  python -m scripts.reconcile_channel_bills --channel wechat --day 2026-12-04 --bill wechat.csv --sqlite site.db
  python -m scripts.reconcile_channel_bills --channel alipay --day 2026-12-04 --bill alipay.csv --site-csv site.csv

输入
  每次选一个渠道和商户，核对同一商户、同一账期的完整原始明细。
  微信使用新版 V3 ALL 文本账单（UTF-8，可带 BOM）。支付宝使用 trade 压缩包中的
  业务明细 CSV（GBK/GB18030 或 UTF-8）。如有压缩包请先在本地解压。
  --through 可指定最后一天（含当天），默认为 --day。本站快照保留历史订单与分录，
  并取在渠道账期结束之后。PostgreSQL 使用 --export-sql 打印 SELECT，
  在隔离恢复库执行后导出 UTF-8 CSV（含表头，NULL 为空），再传给 --site-csv。
  SQLite 使用本地一致性副本，建议用 SQLite 在线备份功能生成。
  若微信申请交易账单返回 NO_STATEMENT_EXIST，将原始 JSON 传给 --bill。
  核对该响应的商户号、ALL 类型及 --day 后，显式传入 --wechat-all-empty-merchant 商户号。
  原始响应只提供错误码和消息，作用范围由操作人确认。每份确认限单日。

核对口径
  微信收款取订单金额，退款取申请退款金额。交易时间对退款表示发起成功时间，
  退款状态使用账单生成时的快照，待处理、失败和异常均要复核。
  微信付款码撤销按退款核对，关联到本站订单时报告 unexpected_wechat_reversal。
  支付宝暂以完成时间定账期，仍待实账确认。金额按业务类型转为正收款或负退款。
  双方按单号允许跨日匹配。反查本站缺失渠道行时以账本时间换算为北京时间，
  跨期入账需结合相邻渠道账单复核。本站每单最多一条全额退款分录，
  渠道的多笔部分退款逐笔检查，退款批次不合并。支付宝自动确认的全额退款若能唯一
  对应到渠道明细，会输出 refund_batch_unconfirmed，由操作人核对退款批次号。

退出码
  0 零差异；1 有待复核差异；2 输入无效或无法读取。
  结果输出 JSON，包含账本分录 ID、账单行号、单号和金额，不含买家账号或商品。

渠道口径依据
  https://pay.wechatpay.cn/doc/v3/merchant/4013071246
  https://pay.wechatpay.cn/doc/v3/merchant/4054257699
  https://s.apifox.cn/apidoc/docs-site/3618910/doc-3270792
  https://aipay.alipay.com/article/3269
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID


CHINA_TIME = timezone(timedelta(hours=8))
PAYMENT = "payment_captured"
REFUND = "refund_issued"
SNAPSHOT_SQL = """
SELECT o.order_id, o.provider_channel AS order_channel, o.provider_trade_no AS order_trade_no,
       o.amount_fen AS order_amount_fen, o.currency AS order_currency, o.paid_at,
       l.entry_id, l.entry_type, l.provider_channel AS ledger_channel, l.provider_trade_no AS ledger_trade_no,
       l.amount_fen AS ledger_amount_fen, l.currency AS ledger_currency, l.idempotency_key, l.created_at AS ledger_at
FROM case_entitlement_orders AS o
LEFT JOIN case_billing_ledger AS l ON l.order_id = o.order_id
ORDER BY o.order_id, l.entry_id
""".strip()
SNAPSHOT_FIELDS = (
    "order_id", "order_channel", "order_trade_no", "order_amount_fen", "order_currency", "paid_at",
    "entry_id", "entry_type", "ledger_channel", "ledger_trade_no",
    "ledger_amount_fen", "ledger_currency", "idempotency_key", "ledger_at",
)
WECHAT_FIELDS = {
    "交易时间", "微信订单号", "商户订单号", "交易状态", "货币种类", "订单金额",
    "微信退款单号", "商户退款单号", "退款状态", "申请退款金额",
}
ALIPAY_FIELDS = {
    "完成时间", "支付宝交易号", "商户订单号", "业务类型", "订单金额（元）", "退款批次号/请求号",
}
ALIPAY_ALIASES = {
    "商家订单号": "商户订单号", "退款批次号": "退款批次号/请求号", "订单金额(元)": "订单金额（元）",
}


@dataclass(frozen=True)
class BillRow:
    line: int
    kind: str
    merchant_order: str
    trade_no: str
    refund_no: str
    provider_refund_no: str
    amount_fen: int
    currency: str
    occurred_at: datetime
    status: str
    revoked: bool


def _id(value: str) -> str:
    return "" if value == "0" else value


def _order_id(value: str) -> str:
    # WeChat uses UUID.hex on checkout, while Alipay sends the hyphenated UUID.
    if len(value) in (32, 36):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    return value


def _fen(value: str, *, refund: bool) -> int:
    pattern = r"-?[0-9]{1,17}(?:\.[0-9]{1,2})?" if refund else r"[0-9]{1,17}(?:\.[0-9]{1,2})?"
    if not re.fullmatch(pattern, value):
        raise ValueError("金额须为元，最多两位小数")
    whole, _, fractional = value.lstrip("-").partition(".")
    amount = int(whole) * 100 + int(fractional.ljust(2, "0"))
    if not 0 < amount < 2**63:
        raise ValueError("金额超出正整数分的范围")
    return -amount if refund else amount


def _bill_row(row: dict[str, str], line: int, *, wechat: bool) -> BillRow:
    revoked = False
    if wechat:
        state = row["交易状态"]
        revoked = state == "REVOKED"
        refund = state == "REFUND" or revoked
        if not (state == "SUCCESS" or refund):
            raise ValueError("交易状态超出微信 ALL 收款与退款格式")
        trade_no = _id(row["微信订单号"])
        refund_no = _id(row["商户退款单号"]) if refund else ""
        provider_refund_no = _id(row["微信退款单号"]) if refund else ""
        amount = row["申请退款金额"] if refund else row["订单金额"]
        currency = row["货币种类"]
        timestamp = row["交易时间"]
        status = row["退款状态"] if refund else "SUCCESS"
        valid_status = status in {"SUCCESS", "PROCESSING", "FAIL", "CHANGE"} or (revoked and not status)
        if refund and (amount.startswith("-") or not valid_status):
            raise ValueError("微信退款金额或退款状态无效")
    else:
        state = row["业务类型"]
        refund = state == "退款"
        if state not in {"交易", "退款"}:
            raise ValueError("支付宝业务类型超出交易与退款格式")
        trade_no = _id(row["支付宝交易号"])
        refund_no = _id(row["退款批次号/请求号"]) if refund else ""
        provider_refund_no = ""
        amount, currency, timestamp, status = row["订单金额（元）"], "CNY", row["完成时间"], "SUCCESS"
    merchant_order = _id(row["商户订单号"])
    if not (merchant_order or trade_no) or not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("订单标识或币种缺失、无效")
    try:
        occurred_at = datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=CHINA_TIME)
    except ValueError:
        raise ValueError("业务时间格式须为 YYYY-MM-DD HH:MM:SS") from None
    return BillRow(line, REFUND if refund else PAYMENT, merchant_order, trade_no, refund_no, provider_refund_no,
                   _fen(amount, refund=refund), currency, occurred_at, status, revoked)


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("微信账单响应含重复 JSON 字段")
    return result


def _check_wechat_no_statement(path: Path) -> None:
    try:
        response = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_json_object)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("微信账单响应须为完整的 UTF-8 JSON") from None
    if not isinstance(response, dict) or set(response) != {"code", "message"}:
        raise ValueError("微信账单响应须包含 code 和 message")
    if response["code"] == "STATEMENT_CREATING":
        raise ValueError("微信账单仍在生成（STATEMENT_CREATING）")
    if (response["code"] != "NO_STATEMENT_EXIST" or not isinstance(response["message"], str)
            or not response["message"].strip()):
        raise ValueError("微信账单响应须为有效的 NO_STATEMENT_EXIST")


def _read_bill(path: Path, channel: str, start: date, end: date) -> list[BillRow]:
    wechat = channel == "wechat"
    data = path.read_bytes()
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if wechat:
            raise
        content = data.decode("gb18030")

    reader = csv.reader(io.StringIO(content, newline=""), strict=True)
    header = []
    rows = []
    summary_width = 0
    finished = False
    merchants = set()
    last_line = 0
    for raw in reader:
        line, last_line = last_line + 1, reader.line_num
        cells = [value.strip().removeprefix("`").strip() for value in raw]
        if not any(cells):
            continue
        if not wechat and cells[0].startswith("#"):
            if "业务明细列表结束" in cells[0]:
                finished = True
            continue
        try:
            if not header:
                header = [ALIPAY_ALIASES.get(cell, cell) if not wechat else cell for cell in cells]
                fields = WECHAT_FIELDS if wechat else ALIPAY_FIELDS
                if finished or not fields.issubset(header) or len(set(header)) != len(header):
                    raise ValueError("表头无效，请使用微信 ALL 或支付宝 trade 的业务明细")
                if wechat and {"退款申请时间", "退款成功时间"} & set(header):
                    raise ValueError("请使用微信 ALL 账单，REFUND 账单缺少收款")
            elif finished:
                raise ValueError("账单结束后仍有明细")
            elif wechat and summary_width:
                if len(cells) != summary_width or cells[0] != str(len(rows)):
                    raise ValueError("明细笔数与微信账单汇总不一致")
                finished = True
            elif wechat and cells[0] == "总交易单数":
                summary_width = len(cells)
            else:
                if len(cells) != len(header):
                    raise ValueError("明细列数与表头不一致")
                fields = dict(zip(header, cells))
                record = _bill_row(fields, line, wechat=wechat)
                if not start <= record.occurred_at.date() < end:
                    raise ValueError("业务时间超出指定账单期间")
                if wechat and fields.get("商户号"):
                    merchants.add(fields["商户号"])
                    if len(merchants) > 1:
                        raise ValueError("单次核对只接受一个微信商户号的账单")
                rows.append(record)
        except ValueError as exc:
            raise ValueError(f"账单第 {line} 行：{exc}") from exc
    if not header or not finished:
        raise ValueError("账单表头缺失或文件未完整结束")
    return rows


def _snapshot(sqlite_path: Path | None, csv_path: Path | None) -> list[dict]:
    if sqlite_path is not None:
        with closing(sqlite3.connect(sqlite_path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            return [dict(row) for row in connection.execute(SNAPSHOT_SQL)]
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        if reader.fieldnames != list(SNAPSHOT_FIELDS):
            raise ValueError("本站 CSV 的表头必须与 --export-sql 输出列一致")
        rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError("本站 CSV 存在列数不符的记录")
    return rows


def _ledger_day(entry: dict) -> date:
    timestamp = datetime.fromisoformat(entry["ledger_at"])
    if timestamp.utcoffset() is None:
        raise ValueError("本站账本时间缺少 UTC 偏移")
    return timestamp.astimezone(CHINA_TIME).date()


def _reconcile(channel: str, bill: list[BillRow], snapshot: list[dict], start: date, end: date) -> list[dict]:
    orders = {row["order_id"]: row for row in snapshot}
    movements = {
        (row["order_id"], row["entry_type"]): row for row in snapshot
        if row["entry_id"] and row["ledger_channel"] == channel
    }
    trades = {row["order_trade_no"]: order_id for order_id, row in orders.items()
              if row["order_channel"] == channel and row["order_trade_no"]}
    trades.update({row["ledger_trade_no"]: row["order_id"] for row in movements.values()})
    refund_orders = Counter()
    refund_trades = Counter()
    if channel == "alipay":
        for row in bill:
            if row.kind == REFUND:
                refund_orders[_order_id(row.merchant_order)] += 1
                refund_trades[row.trade_no] += 1
    observed = set()
    first_lines = {}
    differences = []
    for row in bill:
        merchant_id = _order_id(row.merchant_order)
        trade_id = trades.get(row.trade_no)
        order_id = merchant_id or trade_id
        order = orders.get(order_id)
        key = (order_id, row.kind)
        entry = movements.get(key)
        info = dict(order_id=order_id, merchant_order_no=row.merchant_order, trade_no=row.trade_no,
                    merchant_refund_no=row.refund_no, provider_refund_no=row.provider_refund_no,
                    kind=row.kind, bill_line=row.line, bill_at=row.occurred_at.isoformat(),
                    bill_amount_fen=row.amount_fen, bill_currency=row.currency)
        if row.revoked:
            info.update(bill_trade_status="REVOKED", bill_status=row.status)
        if entry:
            info.update(entry_id=entry["entry_id"], ledger_at=entry["ledger_at"],
                        ledger_amount_fen=int(entry["ledger_amount_fen"]))

        if row.kind == PAYMENT:
            identifiers = [("order", order_id), ("trade", row.trade_no)]
        else:
            identifiers = [("refund", order_id or row.trade_no, row.refund_no),
                           ("provider_refund", row.provider_refund_no)]
        previous = [first_lines.setdefault(identity, row.line) for identity in identifiers if identity[-1]]
        if previous and min(previous) < row.line:
            differences.append(dict(info, code="duplicate_bill_record", first_bill_line=min(previous)))

        if row.kind == REFUND and row.status != "SUCCESS":
            differences.append(dict(info, code="refund_status_unconfirmed", bill_status=row.status))

        if (trade_id and merchant_id and trade_id != merchant_id
                or entry and row.trade_no and entry["ledger_trade_no"] != row.trade_no
                or order and order["order_channel"] == channel and order["order_trade_no"]
                and row.trade_no and order["order_trade_no"] != row.trade_no):
            differences.append(dict(info, code="identity_conflict", trade_order_id=trade_id))
            continue
        if order is None:
            differences.append(dict(info, code="missing_site_order"))
            continue
        if order["order_channel"] not in {None, "", channel}:
            differences.append(dict(info, code="channel_mismatch", order_channel=order["order_channel"]))
            continue

        if row.revoked:
            differences.append(dict(info, code="unexpected_wechat_reversal"))

        if entry is None:
            if row.kind == PAYMENT:
                code = "missing_site_payment" if order["paid_at"] else "possible_missed_callback"
                differences.append(dict(info, code=code))
                if int(order["order_amount_fen"]) != row.amount_fen or order["order_currency"] != row.currency:
                    differences.append(dict(info, code="amount_mismatch", order_amount_fen=int(order["order_amount_fen"]),
                                            order_currency=order["order_currency"]))
            elif row.status == "SUCCESS":
                differences.append(dict(info, code="missing_site_refund"))
            continue
        if row.kind == REFUND:
            ledger_key = entry["idempotency_key"]
            ledger_refund_no = ledger_key.removeprefix("refund:")
            automatic_alipay_refund = channel == "alipay" and ledger_key == f"refund:provider:{order_id}"
            if (
                automatic_alipay_refund and row.status == "SUCCESS" and row.refund_no
                and merchant_id and row.trade_no
                and refund_orders[merchant_id] == refund_trades[row.trade_no] == 1
                and row.amount_fen == int(entry["ledger_amount_fen"]) == -int(order["order_amount_fen"])
                and row.currency == entry["ledger_currency"] == order["order_currency"]
            ):
                differences.append(dict(info, code="refund_batch_unconfirmed", ledger_refund_no=ledger_refund_no))
            elif automatic_alipay_refund or not row.refund_no or ledger_key != f"refund:{row.refund_no}":
                differences.append(dict(info, code="refund_id_mismatch", ledger_refund_no=ledger_refund_no))
                continue

        observed.add(key)
        if int(entry["ledger_amount_fen"]) != row.amount_fen or entry["ledger_currency"] != row.currency:
            differences.append(dict(info, code="amount_mismatch", ledger_currency=entry["ledger_currency"]))

    for key, entry in movements.items():
        if key not in observed and start <= _ledger_day(entry) < end:
            code = "missing_channel_payment" if key[1] == PAYMENT else "missing_channel_refund"
            info = dict(code=code, order_id=key[0], kind=key[1], entry_id=entry["entry_id"],
                        trade_no=entry["ledger_trade_no"], ledger_at=entry["ledger_at"],
                        ledger_amount_fen=int(entry["ledger_amount_fen"]))
            if key[1] == REFUND:
                info["ledger_refund_no"] = entry["idempotency_key"].removeprefix("refund:")
            differences.append(info)
    return differences


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--channel", choices=("wechat", "alipay"))
    parser.add_argument("--bill", type=Path, help="extracted local transaction detail file")
    parser.add_argument("--day", type=date.fromisoformat, help="first bill day in UTC+08:00")
    parser.add_argument("--through", type=date.fromisoformat, help="last bill day, inclusive (defaults to --day)")
    parser.add_argument("--wechat-all-empty-merchant", metavar="MCHID",
                        help="confirm --bill is the saved NO_STATEMENT_EXIST response for this merchant, ALL, and --day")
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--sqlite", type=Path, help="local SQLite snapshot")
    sources.add_argument("--site-csv", type=Path, help="local PostgreSQL projection as UTF-8 CSV with header")
    sources.add_argument("--export-sql", action="store_true", help="print the read-only snapshot SELECT")
    args = parser.parse_args(argv)
    if args.export_sql:
        print(SNAPSHOT_SQL + ";")
        return 0
    if not (args.channel and args.bill and args.day):
        parser.error("--channel, --bill and --day are required for reconciliation")
    last = args.through or args.day
    if last < args.day or last == date.max:
        parser.error("invalid bill period")
    empty_merchant = args.wechat_all_empty_merchant
    if empty_merchant is not None and (
        args.channel != "wechat" or last != args.day or not re.fullmatch(r"[0-9]{8,10}", empty_merchant)
    ):
        parser.error("--wechat-all-empty-merchant 仅适用于微信单日对账，商户号须为 8 至 10 位数字")
    end = last + timedelta(days=1)
    report = dict(channel=args.channel, day=args.day.isoformat(), through=last.isoformat())
    try:
        if empty_merchant is not None:
            _check_wechat_no_statement(args.bill)
            bill = []
            report["wechat_empty_bill"] = dict(merchant_no=empty_merchant, bill_type="ALL")
        else:
            bill = _read_bill(args.bill, args.channel, args.day, end)
        snapshot = _snapshot(args.sqlite, args.site_csv)
        differences = _reconcile(args.channel, bill, snapshot, args.day, end)
    except (OSError, ValueError, csv.Error, sqlite3.Error) as exc:
        print(f"对账输入错误：{exc}", file=sys.stderr)
        return 2
    report.update(bill_records=len(bill), difference_count=len(differences), differences=differences)
    print(json.dumps(report, indent=2))
    return int(bool(differences))


if __name__ == "__main__":
    sys.exit(main())
