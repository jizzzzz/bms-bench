"""Exercise the demo generator through the same report command users run."""
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "tools" / "make_demo_log.py"


def demo_log(path, *options):
    subprocess.run([sys.executable, str(GENERATOR), *options, str(path)], cwd=ROOT, check=True)
    return path


def test_normal_is_the_default(tmp_path):
    default = demo_log(tmp_path / "default.log")
    normal = demo_log(tmp_path / "normal.log", "--scenario", "normal")
    assert default.read_bytes() == normal.read_bytes()


@pytest.mark.parametrize(("scenario", "finding", "other"), [
    ("weak-cell", "imbalance_soc", "temp_warm"),
    ("hot", "temp_warm", "imbalance_soc"),
])
def test_demo_scenario_reports_finding(tmp_path, scenario, finding, other):
    log = demo_log(tmp_path / "demo.log", "--scenario", scenario)
    report = tmp_path / "report.json"
    settings = tmp_path / "settings.json"
    settings.write_text("{}", encoding="utf-8")
    subprocess.run(
        [sys.executable, "-m", "logmon", "report", str(log), "--settings", str(settings),
         "--json", str(report)],
        cwd=ROOT,
        check=True,
    )
    findings = json.loads(report.read_text(encoding="utf-8"))["findings_by_kind"]
    assert findings.get(finding, 0) > 0
    assert other not in findings
