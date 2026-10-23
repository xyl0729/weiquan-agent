"""Vue v2 entry point. Build frontend/ before starting; never silently serve previews."""
from pathlib import Path
from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent
CONTAINER_BUILD = ROOT / "app" / "web-v2"
LOCAL_BUILD = ROOT / "frontend" / "dist"
app = create_app(web_root=CONTAINER_BUILD if CONTAINER_BUILD.is_dir() else LOCAL_BUILD)
