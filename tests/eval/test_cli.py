"""``odp eval run`` 命令行输出测试：即使评估已写入模型卡，摘要也必须完整打印。"""

from types import SimpleNamespace

from click.testing import CliRunner

from odplatform.cli import eval_cmd


def test_eval_run_echoes_summary(monkeypatch) -> None:
    """回归：摘要里的阈值应取自报告而不是结果字典顶层。"""
    report = {
        "overall": {
            "images": 176,
            "gt": 71220,
            "pred": 134702,
            "tp": 63893,
            "fp": 70809,
            "fn": 7327,
            "precision": 0.474329,
            "recall": 0.897122,
            "f1": 0.620555,
            "localization_recall": 0.913887,
            "mAP50": 0.468238,
            "mAP50_95": 0.340499,
        },
        "threshold": 0.15,
        "errors": {"misclassifications": [{"image": "a"}], "false_positives": []},
    }
    result = {
        "dataset": "dsbi",
        "run_id": "20261229-175850-64b5",
        "report": report,
        "model": {
            "name": "braille-yolo",
            "alias": "production",
            "source_run": "20261229-171922-5823",
            "archive": "models/dsbi/braille-yolo",
        },
    }
    monkeypatch.setattr(
        eval_cmd, "load_model_config", lambda _path: SimpleNamespace(dataset="dsbi")
    )
    monkeypatch.setattr(eval_cmd, "evaluate_test", lambda *args, **kwargs: result)
    outcome = CliRunner().invoke(eval_cmd.eval_group, ["run", "--model", "production"])
    assert outcome.exit_code == 0, outcome.output
    assert "阈值 0.15" in outcome.output
    assert "mAP50=0.4682" in outcome.output
    assert "模型卡已更新" in outcome.output
