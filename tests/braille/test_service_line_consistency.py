"""转写结果的行文本与整图文本一致性回归测试。"""

from pathlib import Path

from odplatform.braille.service import transcribe_run
from odplatform.braille.tables import label_from_pattern
from odplatform.common.fileio import read_json, write_json


def _fake_infer(workspace: Path) -> str:
    payload = {
        "schema": "odp.infer.v1",
        "images": [
            {
                "id": "page.jpg",
                "path": "page.jpg",
                "width": 200,
                "height": 120,
                "detections": [
                    {
                        "label": label_from_pattern((2, 4)),
                        "line": 1,
                        "box": [10, 10, 30, 50],
                    },
                    {
                        "label": label_from_pattern((1,)),
                        "line": 1,
                        "box": [32, 10, 52, 50],
                    },
                    {
                        "label": label_from_pattern((1,)),
                        "line": 1,
                        "box": [6, 10, 8, 50],
                    },
                ],
            }
        ],
    }
    run_dir = workspace / "runs" / "demo" / "infer" / "fake"
    run_dir.mkdir(parents=True, exist_ok=True)
    write_json(run_dir / "detections.json", payload)
    return "demo/infer/fake"


def test_line_text_keeps_placeholder_for_empty_tone_token(workspace: Path) -> None:
    """孤立声调 token 的文本为空时，行文本也应显示占位符并与整图文本一致。"""
    outcome = transcribe_run(_fake_infer(workspace))
    image = read_json(outcome.json_path)["images"][0]
    line_texts = [line["text"] for line in image["lines"]]
    assert image["text"] == "\n".join(line_texts)
    assert "〔?〕" in line_texts[0]
    assert any(
        token["kind"] == "tone" and token["text"] == "" and token["suspicious"]
        for token in image["lines"][0]["tokens"]
    )
