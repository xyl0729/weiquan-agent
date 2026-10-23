from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.config import Settings
from app.main import create_app
import uvicorn
settings = Settings(_env_file=None, deployment_mode='local', llm_provider='fake', db_path=ROOT / '.tmp/v2-ui-demo/app.db', attachment_temp_dir=ROOT / '.tmp/v2-ui-demo/attachments', public_base_url='http://127.0.0.1:8000', cors_origins='http://127.0.0.1:8000')
app = create_app(settings, web_root=ROOT / 'frontend/dist')
if __name__ == '__main__':
    uvicorn.run(app, host='127.0.0.1', port=8000)
