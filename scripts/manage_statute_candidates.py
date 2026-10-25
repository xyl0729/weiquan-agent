"""Offline candidate audit/import/list and explicitly approved snapshot building."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.retrieval.candidates import audit_batch  # noqa: E402
from app.retrieval.candidate_store import import_batches, read_candidates  # noqa: E402
from app.retrieval.statute_release import ReleaseError, build_release  # noqa: E402


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    audit = commands.add_parser('audit')
    audit.add_argument('batch', type=Path)
    ingest = commands.add_parser('import')
    ingest.add_argument('batches', nargs='+', type=Path)
    ingest.add_argument('--catalog', required=True, type=Path)
    listing = commands.add_parser('list')
    listing.add_argument('--catalog', required=True, type=Path)
    listing.add_argument('--query', default='')
    listing.add_argument('--limit', type=int, default=20)
    build = commands.add_parser('build')
    build.add_argument('--catalog', required=True, type=Path)
    build.add_argument('--output', required=True, type=Path)
    build.add_argument('--seed', type=Path, default=PROJECT_ROOT/'data/seed_statutes.yaml')
    build.add_argument('--approvals', type=Path)
    build.add_argument('--as-of', required=True, type=date.fromisoformat)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == 'audit':
            result = audit_batch(args.batch)
            result = dict(
                status='pass' if result['integrity_ok'] else 'quarantined',
                batch_id=result['batch_id'], integrity_ok=result['integrity_ok'],
                documents=len(result['documents']), articles=len(result['articles']),
                issues=result['issues'], input_digest=result['input_digest'],
            )
        elif args.command == 'import':
            result = import_batches(args.batches, args.catalog)
            result['status'] = 'imported' if all(b['integrity_ok'] for b in result['batches']) else 'quarantined'
        elif args.command == 'list':
            rows = read_candidates(args.catalog, args.query, args.limit)
            # Deliberately project the public locator/status fields. Arbitrary
            # imported payloads and source URLs can contain collection secrets.
            keys = ('batch_id', 'article_id', 'version_id', 'law_short', 'article_no', 'review_status', 'integrity_ok')
            result = dict(status='listed', candidates=[{key: row[key] for key in keys} for row in rows])
        else:
            result = build_release(args.catalog, args.seed, args.output, as_of=args.as_of, approvals_path=args.approvals)
    except (ValueError, OSError, sqlite3.Error) as exc:
        # Validation details may contain untrusted field values/URLs. Report the
        # exception type, never entire payloads or credentials embedded in them.
        if isinstance(exc, ReleaseError):
            code, message = exc.code, str(exc)
        elif isinstance(exc, FileExistsError):
            code, message = 'output_exists', 'Output path already exists; choose a new path.'
        else:
            code, message = f'{args.command}_input_invalid', 'Offline input validation failed; inspect the supplied files and audit report.'
        print(json.dumps(dict(status='error', stage=args.command, error=type(exc).__name__, code=code, message=message)))
        return 1
    print(json.dumps(result, ensure_ascii=True))
    return 1 if result['status'] == 'quarantined' else 0


if __name__ == '__main__':
    raise SystemExit(main())
