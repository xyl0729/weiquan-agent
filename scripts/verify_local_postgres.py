"""Windows-only disposable PostgreSQL checks, never production credentials/data.

Extract EDB's official PostgreSQL 16 Windows runtime under
.tmp/pg-verification/pgsql first. No installer/system service is used.
Run with no arguments for integration checks, or pass pytest arguments.
Each invocation creates a unique cluster, listens on loopback:15432, uses a
random password, sanitizes logs, and stops only its own cluster in finally.
"""
from pathlib import Path
import os
import secrets
import subprocess
import sys
import uuid

if os.name != 'nt':
    raise SystemExit('Use TEST_POSTGRES_URL with a disposable database on non-Windows hosts.')
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
root = Path(__file__).resolve().parents[1]
binaries = root / '.tmp/pg-verification/pgsql/bin'
if not (binaries / 'postgres.exe').is_file():
    raise SystemExit('Extract official PostgreSQL 16 runtime to .tmp/pg-verification/pgsql first.')
work = root / '.tmp/pg-verification' / ('run-' + uuid.uuid4().hex[:10])
work.mkdir()
cluster = work / 'cluster'
password = secrets.token_hex(24)
pwfile = work / 'init-password'
pwfile.write_text(password, encoding='utf-8')
flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
started = False

def command(name, *args, env=None):
    # A Windows PostgreSQL child inherits pipe handles; capture_output can wait
    # forever after pg_ctl exits. Files avoid waiting for the live server's EOF.
    log = work / (name + '-command.log')
    with log.open('w', encoding='utf-8') as output:
        p = subprocess.run([str(binaries / (name + '.exe')), *map(str, args)], cwd=root,
            env=env, stdout=output, stderr=subprocess.STDOUT, creationflags=flags, timeout=90)
    text = log.read_text(encoding='utf-8', errors='replace').replace(password, '[REDACTED]')
    if p.returncode:
        print(text)
        raise RuntimeError(name + ' failed')
    return text

try:
    command('initdb', '-D', cluster, '-U', 'verification', '-A', 'scram-sha-256', '--pwfile', pwfile, '--encoding=UTF8', '--locale=C')
    pwfile.unlink()
    command('pg_ctl', '-D', cluster, '-l', work / 'server.log', '-o', '-h 127.0.0.1 -p 15432', '-w', 'start')
    started = True
    env = dict(os.environ, PGPASSWORD=password)
    command('createdb', '-h', '127.0.0.1', '-p', '15432', '-U', 'verification', 'weiquan_verification', env=env)
    env['TEST_POSTGRES_URL'] = f'postgresql+psycopg://verification:{password}@127.0.0.1:15432/weiquan_verification'
    env.pop('DATABASE_URL', None)
    env['PATH'] = r'C:\Program Files\Git\bin;' + env.get('PATH', '')
    targets = sys.argv[1:] or ['tests/integration', 'tests/test_regeneration_postgres.py']
    p = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-o', 'faulthandler_timeout=60', *targets],
        cwd=root, env=env, capture_output=True, encoding='utf-8', errors='replace', creationflags=flags, timeout=900)
    output = (p.stdout + p.stderr).replace(password, '[REDACTED]')
    (root / '.tmp/v2-postgres-verification.log').write_text(output, encoding='utf-8')
    print(output[-10000:])
    print('Isolated PostgreSQL test exit:', p.returncode)
    sys.exit(p.returncode)
finally:
    if pwfile.exists():
        pwfile.unlink()
    if started or (cluster / 'postmaster.pid').exists():
        command('pg_ctl', '-D', cluster, '-m', 'fast', '-w', 'stop')
