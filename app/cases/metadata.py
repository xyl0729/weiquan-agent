from pydantic import ValidationError

from app.agent.errors import ConsultationConflictError, DataIntegrityError
from app.cases.schemas import CaseMetadata


def read_metadata(value):
    try:
        return CaseMetadata.model_validate(value)
    except (ValidationError, TypeError, ValueError) as exc:
        raise DataIntegrityError("case_metadata_invalid", "案件目录信息未通过完整性检查") from exc


def changed_metadata(value, *, expected_revision, changes):
    current = read_metadata(value)
    if current.revision != expected_revision:
        raise ConsultationConflictError("案件目录已在其他页面更新，请刷新后重试")
    return CaseMetadata.model_validate(current.model_dump() | changes | {"revision": current.revision + 1}).model_dump()
