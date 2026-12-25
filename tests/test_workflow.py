"""The Pages workflow's order (#2): no build or deploy unless both test jobs passed."""

import re
from pathlib import Path

TEXT = (Path(__file__).resolve().parents[1] / ".github/workflows/pages.yml").read_text()


def jobs():
    parts = re.split(r"^  ([\w-]+):\n", TEXT.split("\njobs:\n", 1)[1], flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def needs(job):
    m = re.search(r"^    needs: (.+)$", jobs()[job], re.M)
    return set(re.findall(r"[\w-]+", m[1])) if m else set()


def test_a_failed_test_job_stops_the_deploy():
    assert set(jobs()) == {"test", "test-compiled", "build", "deploy"}
    assert needs("build") == {"test", "test-compiled"} and "build" in needs("deploy")
    # always(), failure() or continue-on-error would let a job run after a failed one.
    assert not re.search(r"always\(\)|failure\(\)|cancelled\(\)|continue-on-error", TEXT)
    assert 'REQUIRE_COMPILED_SCAN: "1"' in jobs()["test-compiled"]
