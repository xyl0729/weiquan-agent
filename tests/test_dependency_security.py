"""Known-vulnerable dependency floors must not re-enter deployment resolution."""
from pathlib import Path

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('package,vulnerable,safe', [
    ('pypdf', '6.18.1', '6.19.0'),
    ('urllib3', '2.7.0', '2.8.0'),
    ('multidict', '6.7.1', '6.9.1'),
])
def test_production_requirements_exclude_audited_vulnerable_versions(package, vulnerable, safe):
    requirements = {
        req.name.lower(): req
        for raw in (ROOT / 'requirements.txt').read_text().splitlines()
        if (line := raw.strip()) and not line.startswith('#')
        for req in [Requirement(line)]
    }
    assert package in requirements, f'{package} requires an explicit audited security floor'
    versions = requirements[package].specifier
    assert vulnerable not in versions
    assert safe in versions
