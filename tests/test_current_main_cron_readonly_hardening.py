"""Offline regression tests for fail-closed Cron observation in the VPS health workflow."""
from pathlib import Path
import subprocess

WORKFLOW = (
    Path(__file__).resolve().parents[1]
    / ".github/workflows/vps-direct-ssh-system-health-readonly-20261031.yml"
)


def _source():
    return WORKFLOW.read_text(encoding="utf-8")


def _classifier():
    source = _source()
    marker = """          printf '%s\\n' "$cron" | awk '
"""
    assert source.count(marker) == 1
    return source.split(marker, 1)[1].split("\n          '\n", 1)[0]


def _run_classifier(rows):
    result = subprocess.run(
        ["awk", _classifier()],
        input=rows,
        text=True,
        capture_output=True,
        check=True,
        timeout=5,
    )
    return result.stdout.strip()


def test_cron_observation_is_fail_closed_and_exact_empty_state_only():
    source = _source()
    assert 'if cron="$(LC_ALL=C crontab -l 2>&1)"; then' in source
    assert '[[ "$cron" == "no crontab for githubops" ]]' in source
    assert 'HEALTH_FACTORY_CRON_READ=none_installed' in source
    assert 'HEALTH_FACTORY_CRON_READ=unavailable_fail_closed' in source
    assert 'HEALTH_CRITICAL=factory_crontab_unavailable' in source
    assert "crontab -l 2>/dev/null || true" not in source
    assert 'HEALTH_CRITICAL=factory_hold_cron_violation' in source


def test_numeric_classifier_counts_active_tags_only_and_leaks_no_commands():
    rows = """* * * * * /private/secret --token NEVER_PRINT # SAEIT_MASTER_AGENT_V1 SAEIT_FACTORY_EVERY_MINUTE_V1
# * * * * * /private/disabled # SAEIT_FACTORY_LIFECYCLE_12_V1
    # * * * * * /private/disabled2 # SAEIT_FACTORY_LIFECYCLE_12_V1
0 * * * * /private/warehouse # SAEIT_AUTONOMOUS_PRODUCTS_V2 SAEIT_PRODUCTION_WAREHOUSE_V1
0 3 * * * /private/other # SAEIT_FACTORY_UNKNOWN_V1
"""
    output = _run_classifier(rows)
    assert output == (
        "HEALTH_FACTORY_TAG_COUNTS=master:1,minute:1,lifecycle:0,"
        "products:1,warehouse:1,other:1"
    )
    source = _source()
    assert 'HEALTH_FACTORY_UNKNOWN_TAG_IDS=${unknown_tags:-none}' in source
    assert 'if (token !~ /^(SAEIT_MASTER_AGENT_V1|SAEIT_FACTORY_EVERY_MINUTE_V1|SAEIT_FACTORY_LIFECYCLE_12_V1|SAEIT_AUTONOMOUS_PRODUCTS_V2|SAEIT_PRODUCTION_WAREHOUSE_V1)$/) print token' in source
    assert 'SAEIT_[A-Z0-9_]+' in source
    assert 'print line' not in source
    assert "/private/" not in output
    assert "NEVER_PRINT" not in output


def test_empty_and_commented_cron_have_zero_active_tags():
    expected = (
        "HEALTH_FACTORY_TAG_COUNTS=master:0,minute:0,lifecycle:0,"
        "products:0,warehouse:0,other:0"
    )
    assert _run_classifier("") == expected
    assert _run_classifier(
        "# SAEIT_MASTER_AGENT_V1\n  # SAEIT_FACTORY_EVERY_MINUTE_V1\n"
    ) == expected


def test_ssh_pinning_and_existing_stop_policy_remain_intact():
    source = _source()
    assert "StrictHostKeyChecking=yes" in source
    assert "SHA256:AYdzF3K5uSwAXElE1w/dKo04iT2BbMGwHbRA2Cu4rrs" in source
    assert "githubops@178.239.147.150" in source
    assert "if (( cron_observed != 1 )); then" in source
    assert "if (( count > 0 )); then echo \"HEALTH_CRITICAL=factory_hold_cron_violation\"; gate_fail=1; fi" in source
    assert "crontab -e" not in source
    assert "crontab -r" not in source
