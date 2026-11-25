from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _resolve_law_library_db(root: Path = ROOT) -> Path | None:
    for candidate in (
        root / "data" / "law-library.db",
        root / ".tmp" / "law-library-active-20261025.db",
    ):
        if candidate.is_file():
            return candidate
    return None


def build_demo_settings(root: Path = ROOT) -> Settings:
    return Settings(
        _env_file=None,
        deployment_mode="local",
        llm_provider="fake",
        db_path=root / ".tmp/v2-ui-demo/app.db",
        attachment_temp_dir=root / ".tmp/v2-ui-demo/attachments",
        law_library_db_path=_resolve_law_library_db(root),
        public_base_url="http://127.0.0.1:8000",
        cors_origins="http://127.0.0.1:8000",
    )


settings = build_demo_settings()
app = create_app(settings, web_root=ROOT / "frontend/dist")

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
