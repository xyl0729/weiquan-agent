"""Offline platform-provider configuration check; never loads .env or calls models."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pydantic import ValidationError  # noqa: E402
from pydantic_settings import SettingsError  # noqa: E402

from app.config import Settings  # noqa: E402
from app.providers.catalog import ProviderCatalog  # noqa: E402


def build_report(settings: Settings, *, required_providers: tuple[str, ...] = ()) -> dict:
    """Project only public catalog data and safe endpoint origins, never credentials."""
    catalog = ProviderCatalog.from_settings(settings)
    required = tuple(dict.fromkeys((*required_providers, catalog.default_provider_id)))
    errors = []
    for provider_id in required:
        entry = catalog.get(provider_id)
        if entry is None or not entry.available:
            errors.append({
                "code": "required_provider_unconfigured",
                "provider_id": provider_id,
                "hint": f"Inject {provider_id.upper()}_API_KEY into the server process environment; "
                        "recreate the application container after changing its env_file.",
            })
    providers = []
    for entry in catalog.public_entries:
        item = entry.model_dump()
        if entry.id in {"deepseek", "qwen"}:
            endpoint = urlsplit(getattr(settings, f"{entry.id}_base_url"))
            # Omit path/query/userinfo, which must never be copied into deployment logs.
            item["base_url_origin"] = f"{endpoint.scheme}://{endpoint.hostname}"
        providers.append(item)
    return {
        "ready": not errors,
        "deployment_mode": settings.deployment_mode,
        "default_provider_id": catalog.default_provider_id,
        "providers": providers,
        "errors": errors,
        "network_checked": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require", action="append", default=[], choices=("deepseek", "qwen"),
                        help="Require a configured platform provider; repeat for both.")
    args = parser.parse_args(argv)
    try:
        settings = Settings(_env_file=None)
    except (ValidationError, SettingsError) as exc:
        # Even ValidationError.errors() includes raw input by default. Never print it,
        # exception text, context, or a Settings dump.
        fields = (sorted({str(error["loc"][0]) if error["loc"] else "production_configuration"
                          for error in exc.errors(include_input=False, include_context=False)})
                  if isinstance(exc, ValidationError) else [])
        report = {
            "ready": False,
            "network_checked": False,
            "errors": [{"code": "invalid_settings", "fields": fields,
                        "hint": "Correct the process environment using app/config.py production "
                                "requirements; no environment values are printed."}],
        }
        exit_code = 2
    else:
        report = build_report(settings, required_providers=tuple(args.require))
        exit_code = 0 if report["ready"] else 1
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
