from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from dateutil.relativedelta import relativedelta

from app.jurisdiction.schema import (
    JurisdictionBundle,
    JurisdictionDefinition,
    JurisdictionOutcome,
    JurisdictionResult,
    TimeLimitResult,
    normalize_jurisdiction_alias,
)
from app.playbooks.schema import Playbook, TimeLimitDefinition


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_BUNDLE_CORE_FIELDS = frozenset(
    {"code", "name", "aliases", "small_claim_threshold_yuan"}
)
_METADATA_FIELDS = frozenset(
    {"province_code", "as_of", "average_annual_wage_yuan", "source_note"}
)


@dataclass(frozen=True, slots=True)
class JurisdictionMetadata:
    code: str
    name: str
    province_code: str | None = None
    as_of: str | None = None
    average_annual_wage_yuan: float | None = None
    small_claim_threshold_yuan: float | None = None
    source_note: str = ""

    @property
    def average_monthly_wage_yuan(self) -> float | None:
        if self.average_annual_wage_yuan is None:
            return None
        return round(self.average_annual_wage_yuan / 12.0, 2)

    @property
    def agreed_small_claim_max_yuan(self) -> float | None:
        if self.average_annual_wage_yuan is not None:
            return round(self.average_annual_wage_yuan * 2.0, 2)
        if self.small_claim_threshold_yuan is not None:
            return round(self.small_claim_threshold_yuan * 4.0, 2)
        return None


class JurisdictionRegistry:
    def __init__(
        self,
        bundle: JurisdictionBundle,
        *,
        metadata: dict[str, JurisdictionMetadata] | None = None,
    ) -> None:
        self.bundle = bundle
        self._by_code = {
            item.code: item
            for item in bundle.jurisdictions
        }
        self._metadata = dict(metadata or {})
        self._aliases: dict[str, str] = {}
        for item in bundle.jurisdictions:
            for alias in [item.code, item.name, *item.aliases]:
                self._aliases[normalize_jurisdiction_alias(alias)] = item.code

    @classmethod
    def from_path(cls, path: Path) -> "JurisdictionRegistry":
        resolved = path.resolve()
        if not resolved.is_relative_to(PROJECT_ROOT):
            raise ValueError("辖区配置必须位于项目内")
        if not resolved.is_file():
            raise FileNotFoundError(f"辖区配置不存在: {resolved}")
        with resolved.open("r", encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
        if not isinstance(raw, dict):
            raise ValueError("辖区配置根节点必须是对象")

        raw_items = raw.get("jurisdictions")
        if not isinstance(raw_items, list):
            raise ValueError("辖区配置 jurisdictions 必须是列表")

        cleaned_items: list[dict[str, Any]] = []
        metadata_by_code: dict[str, JurisdictionMetadata] = {}
        allowed_keys = _BUNDLE_CORE_FIELDS | _METADATA_FIELDS
        for entry in raw_items:
            if not isinstance(entry, dict):
                raise ValueError("辖区条目必须是对象")
            unknown_keys = set(entry) - allowed_keys
            if unknown_keys:
                raise ValueError(
                    f"辖区配置包含未知字段: {', '.join(sorted(unknown_keys))}"
                )
            core_entry = {
                key: entry[key]
                for key in _BUNDLE_CORE_FIELDS
                if key in entry
            }
            cleaned_items.append(core_entry)

            code = entry.get("code")
            name = entry.get("name")
            if isinstance(code, str) and isinstance(name, str):
                avg_wage = entry.get("average_annual_wage_yuan")
                threshold = entry.get("small_claim_threshold_yuan")
                metadata_by_code[code] = JurisdictionMetadata(
                    code=code,
                    name=name,
                    province_code=(
                        str(entry["province_code"])
                        if entry.get("province_code") is not None
                        else None
                    ),
                    as_of=(
                        str(entry["as_of"])
                        if entry.get("as_of") is not None
                        else None
                    ),
                    average_annual_wage_yuan=(
                        float(avg_wage) if avg_wage is not None else None
                    ),
                    small_claim_threshold_yuan=(
                        float(threshold) if threshold is not None else None
                    ),
                    source_note=str(entry.get("source_note") or ""),
                )

        bundle_payload = {
            key: value
            for key, value in raw.items()
            if key != "jurisdictions"
        }
        bundle_payload["jurisdictions"] = cleaned_items
        return cls(
            JurisdictionBundle.model_validate(bundle_payload),
            metadata=metadata_by_code,
        )

    def resolve(
        self,
        value: str | None,
    ) -> JurisdictionDefinition | None:
        normalized = normalize_jurisdiction_alias(value or "")
        if not normalized:
            return self._by_code[self.bundle.default_code]
        code = self._aliases.get(normalized)
        return self._by_code.get(code) if code else None

    def get_metadata(self, code: str) -> JurisdictionMetadata | None:
        return self._metadata.get(code)

    def list_provincial_jurisdictions(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for item in self.bundle.jurisdictions:
            if item.code == self.bundle.default_code:
                continue
            meta = self._metadata.get(item.code)
            avg_annual = (
                meta.average_annual_wage_yuan if meta is not None else None
            )
            avg_monthly = (
                meta.average_monthly_wage_yuan if meta is not None else None
            )
            agreed_max = (
                meta.agreed_small_claim_max_yuan
                if meta is not None
                else (
                    round(item.small_claim_threshold_yuan * 4.0, 2)
                    if item.small_claim_threshold_yuan is not None
                    else None
                )
            )
            results.append(
                {
                    "code": item.code,
                    "province_code": meta.province_code if meta else None,
                    "name": item.name,
                    "aliases": list(item.aliases),
                    "as_of": meta.as_of if meta else None,
                    "average_annual_wage_yuan": avg_annual,
                    "average_monthly_wage_yuan": avg_monthly,
                    "small_claim_threshold_yuan": (
                        item.small_claim_threshold_yuan
                    ),
                    "agreed_small_claim_max_yuan": agreed_max,
                    "source_note": meta.source_note if meta else "",
                }
            )
        return results


def evaluate_jurisdiction(
    playbook: Playbook,
    registry: JurisdictionRegistry,
    *,
    jurisdiction: str | None,
    facts: dict[str, Any],
    today: date | None = None,
) -> JurisdictionOutcome:
    time_limit = (
        calculate_time_limit(
            playbook.time_limit,
            facts,
            today=today,
        )
        if playbook.time_limit is not None
        else None
    )
    resolved = registry.resolve(jurisdiction)
    if resolved is None:
        requested = (jurisdiction or "").strip()
        message = (
            f"辖区“{requested}”未在本地核验配置中登记，"
            "不能推测当地标准。"
        )
        return JurisdictionOutcome(
            status="escalate",
            jurisdiction=JurisdictionResult(
                status="unknown",
                messages=[message],
            ),
            time_limit=time_limit,
            limitations=[message],
        )

    if resolved.code == registry.bundle.default_code:
        messages = ["仅应用项目内已登记的全国性规则。"]
    else:
        meta = registry.get_metadata(resolved.code)
        threshold = resolved.small_claim_threshold_yuan
        if threshold is not None:
            as_of_part = (
                f"（{meta.as_of}年度参考）"
                if meta and meta.as_of
                else ""
            )
            agreed_max = (
                meta.agreed_small_claim_max_yuan
                if meta is not None
                else round(threshold * 4.0, 2)
            )
            messages = [
                f"已匹配{resolved.name}小额诉讼参考标准{as_of_part}："
                f"法定一审终审标的额上限约 {threshold:,.0f} 元"
                f"（超过 {threshold:,.0f} 元至约 {agreed_max:,.0f} 元以内可由双方约定适用）；"
                "请以受理法院最新公布标准为准。"
            ]
        else:
            messages = [f"已匹配辖区：{resolved.name}。"]

    jurisdiction_status = "supported"
    outcome_status = "ok"
    limitations: list[str] = []
    if (
        playbook.jurisdiction_mode == "required"
        and resolved.small_claim_threshold_yuan is None
    ):
        jurisdiction_status = "local_data_missing"
        outcome_status = "escalate"
        message = (
            "该场景需要当地金额或程序标准，但本地核验配置尚未登记，"
            "请向受理法院或当地专业人员核实。"
        )
        messages.append(message)
        limitations.append(message)

    return JurisdictionOutcome(
        status=outcome_status,
        jurisdiction=JurisdictionResult(
            code=resolved.code,
            name=resolved.name,
            status=jurisdiction_status,
            small_claim_threshold_yuan=(
                resolved.small_claim_threshold_yuan
            ),
            messages=messages,
        ),
        time_limit=time_limit,
        limitations=limitations,
    )


def calculate_time_limit(
    specification: TimeLimitDefinition,
    facts: dict[str, Any],
    *,
    today: date | None = None,
) -> TimeLimitResult:
    raw_start = facts.get(specification.start_slot)
    if raw_start is None:
        return TimeLimitResult(
            label=specification.label,
            status="unknown",
            legal_ref=specification.legal_ref,
            reminder=specification.reminder,
        )
    try:
        start = (
            raw_start
            if isinstance(raw_start, date)
            else date.fromisoformat(str(raw_start))
        )
    except (TypeError, ValueError):
        return TimeLimitResult(
            label=specification.label,
            status="unknown",
            legal_ref=specification.legal_ref,
            reminder=specification.reminder,
        )

    if specification.unit == "days":
        deadline = start + relativedelta(days=specification.amount)
    elif specification.unit == "months":
        deadline = start + relativedelta(months=specification.amount)
    else:
        deadline = start + relativedelta(years=specification.amount)

    current = today or date.today()
    remaining_days = (deadline - current).days
    if remaining_days < 0:
        status = "expired"
    elif remaining_days == 0:
        status = "due_today"
    else:
        status = "active"
    return TimeLimitResult(
        label=specification.label,
        status=status,
        start_date=start,
        deadline=deadline,
        remaining_days=remaining_days,
        legal_ref=specification.legal_ref,
        reminder=specification.reminder,
    )
