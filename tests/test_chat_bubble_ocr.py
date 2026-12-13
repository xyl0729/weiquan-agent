"""Tests for geometric left/right chat-bubble speaker detection in OCR."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from app.attachments.extractors import (
    LocalDocumentExtractor,
    OcrEngine,
    OcrSpan,
    _OrderedSpan,
    _format_chat_screenshot_lines,
)


def _box_span(
    text: str,
    left: float,
    top: float,
    right: float,
    bottom: float,
    *,
    confidence: float = 0.96,
) -> OcrSpan:
    return OcrSpan(
        text=text,
        confidence=confidence,
        box=(
            (left, top),
            (right, top),
            (right, bottom),
            (left, bottom),
        ),
    )


def _ordered(
    text: str,
    left: float,
    top: float,
    right: float,
    bottom: float,
    *,
    confidence: float = 0.96,
) -> _OrderedSpan:
    return _OrderedSpan(
        text=text,
        confidence=confidence,
        left=left,
        top=top,
        right=right,
        bottom=bottom,
    )


class _FakeOcr(OcrEngine):
    def __init__(self, spans: tuple[OcrSpan, ...]) -> None:
        self._spans = spans

    def recognize(self, image: Image.Image) -> tuple[OcrSpan, ...]:
        del image
        return self._spans


def test_wechat_style_chat_screenshot_annotates_speakers_and_timestamps(
    tmp_path: Path,
) -> None:
    img_path = tmp_path / "wechat_chat.png"
    Image.new("RGB", (1000, 1800), "white").save(img_path)

    # Realistic 1000px-wide mobile chat screenshot:
    # - top phone status bar (9:41 / 5G)
    # - centered timestamp
    # - left bubble (2 wrapped lines)
    # - right bubble (1 short line)
    # - centered timestamp
    # - right bubble (2 wrapped lines, second line short tail with low confidence)
    # - left bubble (1 short line)
    spans = (
        _box_span("9:41", 30, 10, 95, 38),
        _box_span("5G", 880, 10, 950, 38),
        _box_span("昨天 14:20", 420, 140, 580, 170),
        _box_span("房子退租押金3000元我先扣1000", 160, 220, 740, 255),
        _box_span("当做保洁和墙面磨损费", 160, 265, 520, 300),
        _box_span("合同没约定保洁费，墙面也是正常使用", 260, 360, 840, 395),
        _box_span("10:05", 455, 460, 545, 490),
        _box_span("请你按合同在退房后三个工作日内", 260, 540, 840, 575),
        _box_span("全额退还押金", 260, 585, 500, 620, confidence=0.62),
        _box_span("不行，最多退2000", 160, 690, 460, 725),
    )

    result = LocalDocumentExtractor(
        ocr_engine=_FakeOcr(spans),
        low_confidence_threshold=0.75,
    ).extract(img_path)

    assert [b.text for b in result.blocks] == [
        "[时间] 昨天 14:20",
        "[对方/左侧] 房子退租押金3000元我先扣1000当做保洁和墙面磨损费",
        "[我方/右侧] 合同没约定保洁费，墙面也是正常使用",
        "[时间] 10:05",
        "[我方/右侧] 请你按合同在退房后三个工作日内全额退还押金",
        "[对方/左侧] 不行，最多退2000",
    ]
    # Low-confidence span inside wrapped bubble must still propagate low_confidence warning
    assert result.warnings == ("low_confidence",)
    assert result.blocks[4].confidence == 0.62


def test_minimal_two_bubble_chat_with_timestamp_triggers() -> None:
    spans = (
        _ordered("2026年8月7日 09:30", 350, 80, 650, 110),
        _ordered("这批货暂时发不了", 150, 170, 480, 205),
        _ordered("那请今天把货款退给我", 420, 260, 840, 295),
    )
    formatted = _format_chat_screenshot_lines(spans, image_width=1000)
    assert formatted is not None
    assert [s.text for s in formatted] == [
        "[时间] 2026年8月7日 09:30",
        "[对方/左侧] 这批货暂时发不了",
        "[我方/右侧] 那请今天把货款退给我",
    ]


def test_contract_and_letter_with_signature_never_trigger_chat_parser() -> None:
    # Full-width contract paragraphs + bottom-right signature
    contract_spans = (
        _ordered("房屋租赁合同", 400, 50, 600, 90),
        _ordered("甲方（出租方）与乙方（承租方）就北京市朝阳区房屋租赁事宜达成如下协议：", 60, 140, 940, 175),
        _ordered("第一条 租赁期限自2025年1月1日起至2026年1月1日止，月租金5000元。", 60, 220, 930, 255),
        _ordered("甲方签字：张三", 650, 420, 880, 455),
    )
    assert _format_chat_screenshot_lines(contract_spans, image_width=1000) is None

    # Short 2-line notice (top-left greeting + bottom-right date) must not false-trigger
    short_notice = (
        _ordered("致：某某公司", 100, 100, 320, 135),
        _ordered("2026年8月7日", 640, 300, 880, 335),
    )
    assert _format_chat_screenshot_lines(short_notice, image_width=1000) is None


def test_two_column_invoice_or_table_never_triggers_chat_parser() -> None:
    # Two-column key/value receipt/table
    table_spans = (
        _ordered("商品名称", 80, 100, 240, 130),
        _ordered("金额：299.00元", 660, 100, 900, 130),
        _ordered("下单时间", 80, 180, 240, 210),
        _ordered("2026-08-07", 700, 180, 900, 210),
        _ordered("实付合计", 80, 260, 240, 290),
        _ordered("299.00元", 720, 260, 900, 290),
    )
    assert _format_chat_screenshot_lines(table_spans, image_width=1000) is None


def test_single_sided_left_only_list_never_triggers_chat_parser() -> None:
    left_only = (
        _ordered("1. 劳动合同复印件", 120, 100, 450, 130),
        _ordered("2. 银行工资流水", 120, 170, 430, 200),
        _ordered("3. 考勤打卡记录", 120, 240, 430, 270),
        _ordered("4. 解除劳动合同通知书", 120, 310, 520, 340),
    )
    assert _format_chat_screenshot_lines(left_only, image_width=1000) is None
