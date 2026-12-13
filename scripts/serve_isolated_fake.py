import asyncio
from pathlib import Path
import shutil
import sys
import threading
import time
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings
from app.main import create_app
from app.attachments.service import AttachmentService
from tests.test_api import ApiExtractionWorker
from tests.test_pipeline import make_pipeline

DATA_DIR = ROOT / ".tmp" / "v2-compact-composer" / "server_data"
if DATA_DIR.exists():
    shutil.rmtree(DATA_DIR, ignore_errors=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)

pipeline, store = make_pipeline(DATA_DIR)
settings = Settings(
    _env_file=None,
    deployment_mode="local",
    public_base_url="http://127.0.0.1:8000",
    cors_origins="http://127.0.0.1:8000",
    llm_provider="fake",
    db_path=store.path,
    statutes_db_path=pipeline.settings.statutes_db_path,
    attachment_temp_dir=DATA_DIR / "attachments",
)
pipeline.settings = settings
service = AttachmentService(
    pipeline.attachments,
    temp_dir=settings.attachment_temp_path,
    max_file_bytes=settings.max_attachment_bytes,
    max_pdf_pages=settings.max_attachment_pdf_pages,
    max_image_pixels=settings.max_attachment_image_pixels,
    max_extracted_chars=settings.max_attachment_extracted_chars,
    low_confidence_threshold=settings.attachment_low_confidence_threshold,
    extraction_timeout_seconds=settings.attachment_extraction_timeout_seconds,
    worker=ApiExtractionWorker(),
)

# Seed synthetic history
async def seed_data():
    res1 = await pipeline.consult(message="房东不退押金2000元，租期已满房屋完好，合同没有扣款约定。")
    res2 = await pipeline.consult(message="公司拒付加班费8600元，拒付日期2026-03-15，我有考勤记录和工资条。")
    print(f"Seeded 2 synthetic sessions: {res1.session_id}, {res2.session_id}")

asyncio.run(seed_data())

web_root = ROOT / "frontend" / "dist"
app = create_app(settings, pipeline=pipeline, web_root=web_root)
app.state.attachment_store = pipeline.attachments
app.state.attachment_service = service

if __name__ == "__main__":
    print("Starting isolated synthetic server on http://127.0.0.1:8000 ...")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
