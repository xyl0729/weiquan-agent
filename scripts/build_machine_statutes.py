"""Build/verify/install a saved official machine statute bundle, entirely offline."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.retrieval.machine_release import build_machine_release, install_machine_bundle, verify_machine_release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch', type=Path, action='append', default=[])
    parser.add_argument('--seed', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--as-of', type=date.fromisoformat, default=date.today())
    parser.add_argument('--verify', type=Path)
    parser.add_argument('--bundle', type=Path, help='Install a saved bundle to a NEW --output SQLite path')
    args = parser.parse_args()
    try:
        if args.verify:
            result = verify_machine_release(args.verify, as_of=args.as_of)
        elif args.bundle and args.output:
            result = install_machine_bundle(args.bundle, args.output, as_of=args.as_of)
        elif args.batch and args.seed and args.output:
            result = build_machine_release(args.batch, args.seed, args.output, as_of=args.as_of)
            result = {k: v for k, v in result.items() if k not in ['documents', 'inputs']}
        else:
            parser.error('supply --verify, or --bundle/--output, or --batch/--seed/--output')
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    except (ValueError, OSError) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
