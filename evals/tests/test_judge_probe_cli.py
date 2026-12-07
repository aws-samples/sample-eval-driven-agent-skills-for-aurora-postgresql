from aurora_pg_evals import cli
from aurora_pg_evals.models import AnswerQualityResult


class ProbeJudge:
    model_id = "test.judge"

    def score(self, prompt, response, expected_response, ground_truth):
        assert "judgeable" in prompt
        assert "no database claim" in expected_response.lower()
        assert len(ground_truth) == 2
        return AnswerQualityResult("PASS", "Transport and parser are usable.")


def test_probe_judge_reports_the_categorical_result(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_make_judge", lambda: ProbeJudge())
    assert cli.main(["probe-judge"]) == cli.EXIT_OK
    output = capsys.readouterr().out
    assert '"model": "test.judge"' in output
    assert '"verdict": "PASS"' in output


def test_probe_judge_fails_when_request_or_parsing_fails(monkeypatch, capsys):
    class BrokenJudge:
        def score(self, *args):
            raise RuntimeError("unparseable response")

    monkeypatch.setattr(cli, "_make_judge", lambda: BrokenJudge())
    assert cli.main(["probe-judge"]) == cli.EXIT_UNUSABLE
    assert "unparseable response" in capsys.readouterr().err
