"""Run Antigravity with a localhost-only, metadata-only progress surface."""
from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import threading


class Progress:
    def __init__(self):
        self.lock = threading.Lock()
        self.events = deque(maxlen=200)
        self.status = 'starting'
        self.updated_at = None

    def feed(self, item):
        if not isinstance(item, dict):
            return
        step = item.get('step_update')
        safe = None
        if item.get('event') == 'step_update' and isinstance(step, dict):
            index, state, tool = step.get('step_index'), step.get('state'), step.get('tool_name')
            if type(index) is int and index >= 0 and state in {'ACTIVE', 'DONE', 'ERROR', 'CANCELLED'}:
                safe = {'step': index, 'state': state,
                    'tool': tool if isinstance(tool, str) and re.fullmatch(r'[A-Za-z0-9_:.-]{1,80}', tool) else None,
                    'kind': 'tool' if step.get('step_type') == 'tool' else 'agent'}
        elif item.get('event') == 'result':
            result = item.get('result')
            self.finish('turn_finished' if isinstance(result, dict) and result.get('status') == 'SUCCESS' else 'error')
            return
        if safe:
            with self.lock:
                safe['at'] = datetime.now(timezone.utc).isoformat()
                self.updated_at = safe['at']
                self.status = 'running'
                self.events.append(safe)

    def finish(self, status):
        with self.lock:
            self.status = status if status in {'turn_finished', 'error'} else 'error'
            self.updated_at = datetime.now(timezone.utc).isoformat()

    def snapshot(self):
        with self.lock:
            return {'status': self.status, 'updated_at': self.updated_at,
                'events': list(self.events), 'notice': 'CLI回合结束后仍需独立验证，页面不展示内部推理或原始工具内容。'}


def make_handler(progress, html):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.path == '/api/progress':
                content = json.dumps(progress.snapshot(), ensure_ascii=False).encode('utf-8')
                kind = 'application/json; charset=utf-8'
            elif self.path == '/':
                if html.is_file():
                    content, kind = html.read_bytes(), 'text/html; charset=utf-8'
                else:
                    content = json.dumps(progress.snapshot(), ensure_ascii=False, indent=2).encode('utf-8')
                    kind = 'text/plain; charset=utf-8'
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            if self.path == '/' and not html.is_file():
                self.send_header('Refresh', '3')
            self.end_headers()
            self.wfile.write(content)
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cli', required=True)
    parser.add_argument('--prompt-file', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--html', type=Path, required=True)
    parser.add_argument('--conversation')
    parser.add_argument('--port', type=int, default=8767)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    progress = Progress()
    # Bind before launching a billable CLI task so port conflicts cannot orphan it.
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(progress, args.html))
    prompt = args.prompt_file.read_text(encoding='utf-8')
    command = [args.cli, '--dangerously-skip-permissions', '--output-format', 'stream-json',
        '--print-timeout', '25m', '--print', prompt]
    if args.conversation:
        command[1:1] = ['--conversation', args.conversation]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding='utf-8', errors='replace')

    def read_events():
        with (args.output_dir / 'raw-events.jsonl').open('w', encoding='utf-8') as raw:
            for line in process.stdout:
                raw.write(line); raw.flush()
                try:
                    progress.feed(json.loads(line))
                except (ValueError, TypeError):
                    pass
                (args.output_dir / 'progress.json').write_text(json.dumps(progress.snapshot(), ensure_ascii=False), encoding='utf-8')
        code = process.wait()
        if progress.snapshot()['status'] not in {'turn_finished', 'error'}:
            progress.finish('turn_finished' if code == 0 else 'error')
        (args.output_dir / 'progress.json').write_text(json.dumps(progress.snapshot(), ensure_ascii=False), encoding='utf-8')

    threading.Thread(target=read_events, daemon=True).start()
    print(f'Antigravity progress: http://127.0.0.1:{args.port}/', flush=True)
    try:
        server.serve_forever()
    finally:
        if process.poll() is None:
            process.terminate()
        server.server_close()


if __name__ == '__main__':
    main()
