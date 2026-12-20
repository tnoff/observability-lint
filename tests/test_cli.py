"""The command line."""
import pytest

from observability_lint import cli


def test_check_reports_what_the_manifests_declare(tmp_path, capsys):
    (tmp_path / "telemetry.yaml").write_text("spans:\n  a: {}\nmetrics:\n  m: {}\n", encoding="utf-8")
    assert cli.main(["check", str(tmp_path)]) == 0
    assert capsys.readouterr().out == ("1 manifest(s): 1 metrics, 1 spans, 0 logs\n"
                                        "0 quer(ies) in observability/\n")


def test_check_fails_when_there_is_no_manifest(tmp_path, capsys):
    assert cli.main(["check", str(tmp_path)]) == 1
    assert f"no telemetry.yaml under {tmp_path}" in capsys.readouterr().err


def test_a_command_is_required():
    with pytest.raises(SystemExit):
        cli.main([])
