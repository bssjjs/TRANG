"""盲文预处理运行与转写运行的服务层测试（使用临时工作区）。"""

from pathlib import Path

import numpy as np

from odplatform.braille.preprocess import PreprocessParams, write_image
from odplatform.braille.service import preprocess_path, transcribe_run
from odplatform.braille.tables import label_from_pattern
from odplatform.common.fileio import read_json, write_json


def _dot_image(width=360, height=420):
    image = np.full((height, width, 3), 200, dtype=np.uint8)
    for row in range(60, height - 60, 40):
        for col in range(60, width - 60, 30):
            image[row : row + 6, col : col + 6] = 0
    return image


def test_preprocess_path_writes_run_artifacts(workspace: Path, tmp_path: Path):
    image_path = tmp_path / "sample.png"
    write_image(image_path, _dot_image())
    outcome = preprocess_path(
        image_path,
        params=PreprocessParams(blur_threshold=0.0, min_contrast=0.0, min_side=1),
        dataset="demo",
    )
    assert outcome.run_ref.startswith("demo/preprocess/")
    assert outcome.report_path.is_file()
    assert outcome.json_path.is_file()
    assert outcome.summary["images"] == 1
    assert outcome.summary["ok"] == 1
    payload = read_json(outcome.json_path)
    assert payload["schema"] == "odp.braille.preprocess.v1"
    assert payload["summary"]["images"] == 1
    assert payload["images"][0]["quality"]["ok"] is True
    assert "预处理" in outcome.report_path.read_text(encoding="utf-8")


def _infer_payload(detections, *, width=200, height=120):
    return {
        "schema": "odp.infer.v1",
        "images": [
            {
                "id": "page.jpg",
                "path": "page.jpg",
                "width": width,
                "height": height,
                "detections": detections,
            }
        ],
    }


def _det(pattern, *, box, line=1, **extra):
    item = {"label": label_from_pattern(pattern), "line": line, "box": box}
    item.update(extra)
    return item


def _fake_infer(workspace: Path, payload, ref="demo/infer/fake"):
    run_dir = workspace / "runs" / "demo" / "infer" / "fake"
    run_dir.mkdir(parents=True, exist_ok=True)
    write_json(run_dir / "detections.json", payload)
    return ref


def test_transcribe_run_uses_box_gaps_and_writes_outputs(workspace: Path):
    # sh 在 x=20-40，i 在 x=90-110；格宽中位数 20，间距 50 > 30，应拆成 shi + yi。
    payload = _infer_payload(
        [
            _det((1, 5, 6), box=[20, 20, 40, 60]),
            _det((2, 4), box=[90, 20, 110, 60]),
        ]
    )
    ref = _fake_infer(workspace, payload)
    outcome = transcribe_run(ref)
    assert outcome.run_ref.startswith("demo/transcribe/")
    assert outcome.summary["images"] == 1
    assert outcome.summary["cells"] == 2
    assert outcome.text_path.is_file()
    assert outcome.report_path.is_file()
    data = read_json(outcome.json_path)
    tokens = data["images"][0]["lines"][0]["tokens"]
    assert [token["pinyin"] for token in tokens] == ["shi", "yi"]
    assert "text" in data["images"][0]
    assert "转写" in outcome.report_path.read_text(encoding="utf-8")


def test_transcribe_run_marks_unknown_and_respects_preferred_phrases(workspace: Path):
    payload = _infer_payload(
        [
            _det((1, 5, 6), box=[10, 10, 20, 30]),
            _det((2, 4), box=[22, 10, 32, 30]),
            _det((2, 4, 5), box=[40, 10, 50, 30]),
            _det((3, 5, 6), box=[52, 10, 62, 30]),
            _det((6,), box=[70, 10, 80, 30]),
        ]
    )
    ref = _fake_infer(workspace, payload)
    outcome = transcribe_run(ref, preferred_phrases=["诗人"])
    image = outcome.images[0]
    assert "诗人" in image["text"]
    assert image["unknown_cells"] == 1
    assert any(token["kind"] == "unknown" for token in image["lines"][0]["tokens"])
