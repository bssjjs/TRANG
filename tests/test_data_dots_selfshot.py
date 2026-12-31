"""自拍凸点数据入口测试：人工标注模板、漏点/多点检查、按页划分与背面干扰提示。"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from odplatform.common.fileio import read_json, read_jsonl, write_json
from odplatform.common.paths import get_workspace, processed_dir
from odplatform.data.dots import (
    DotsDataError,
    build_selfshot_dataset,
    cell_dot_slots,
    check_dots_dataset,
    import_selfshot,
    write_selfshot_annotation_template,
)


def _write_image(path: Path, *, width: int = 240, height: int = 320, value: int = 180) -> None:
    """用编码后的字节写入测试图片，避免 Windows 下 OpenCV 对中文路径的限制。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.full((height, width, 3), value, dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(encoded.tobytes())


def _make_photo_dir(root: Path) -> Path:
    """构造三张带页/正反面命名的自拍图：第 1 页正反面与第 2 页正面。"""
    photos = root / "photos"
    _write_image(photos / "第01页_+recto.png", value=170)
    _write_image(photos / "第01页_+verso.png", value=190)
    _write_image(photos / "第02页_+recto.png", value=210)
    return photos


def test_selfshot_import_writes_template_and_never_overwrites(
    tmp_path: Path, workspace: Path
) -> None:
    """导入自拍图登记清单与模板；重复导入跳过且不覆盖人工已填写的模板。"""
    photos = _make_photo_dir(tmp_path)
    # 同内容不同文件名应被哈希去重逻辑跳过。
    _write_image(photos / "第01页_+recto_副本.png", value=170)
    result = import_selfshot(photos, "my_selfshot")
    assert result["imported"] == 3
    assert result["skipped"] == 1
    assert result["total"] == 3
    assert result["template_created"] is True
    template_path = Path(result["template"])
    assert (
        template_path
        == get_workspace()
        / "data"
        / "raw"
        / "selfshot"
        / "my_selfshot"
        / "annotations.template.json"
    )
    template = read_json(template_path)
    assert template["dataset"] == "my_selfshot"
    assert template["splits"] == {"page01": "train", "page02": "train"}
    assert len(template["annotations"]) == 3
    by_original = {item["original_name"]: item for item in template["annotations"]}
    assert by_original["第01页_+recto.png"]["page"] == "page01"
    assert by_original["第01页_+recto.png"]["side"] == "recto"
    assert by_original["第01页_+verso.png"]["side"] == "verso"
    assert by_original["第01页_+recto.png"]["dots"] == []
    assert by_original["第01页_+recto.png"]["cells"] == []

    # 模拟人工编辑模板后再次导入：模板内容必须保持不变。
    template["splits"]["page01"] = "val"
    write_json(template_path, template)
    again = import_selfshot(photos, "my_selfshot")
    assert again["imported"] == 0
    assert again["total"] == 3
    assert again["template_created"] is False
    assert read_json(template_path)["splits"]["page01"] == "val"

    # 模板生成命令也不覆盖已存在的输出文件。
    with pytest.raises(DotsDataError, match="标注模板已存在"):
        write_selfshot_annotation_template("my_selfshot")
    new_target = write_selfshot_annotation_template("my_selfshot", tmp_path / "new-template.json")
    assert read_json(new_target)["splits"]["page01"] == "train"


def test_selfshot_build_supports_cells_dots_and_both_together(
    tmp_path: Path, workspace: Path
) -> None:
    """自拍标注可按 cells 展开、直接给 dots 或二者同时给出去重检查，并按页划分。"""
    photos = _make_photo_dir(tmp_path)
    import_selfshot(photos, "my_selfshot")
    raw_dir = get_workspace() / "data" / "raw" / "selfshot" / "my_selfshot"
    template = read_json(raw_dir / "annotations.template.json")
    # 模板默认每页各自拆分；这里改为第 1 页整页进验证集、第 2 页进训练集。
    template["splits"] = {"page01": "val", "page02": "train"}
    by_original = {item["original_name"]: item for item in template["annotations"]}
    cell_box = [40.0, 40.0, 140.0, 200.0]
    mask = 1 | 2 | 8  # 点 1、2、4 凸起
    expected_boxes = [slot["box"] for slot in cell_dot_slots(cell_box, mask) if slot["present"]]
    # 第 1 页正面：cells 与 dots 同时给出且完全一致（覆盖通过）。
    recto = by_original["第01页_+recto.png"]
    recto["cells"] = [{"box": cell_box, "mask": mask}]
    recto["dots"] = expected_boxes
    # 第 1 页反面：只给 cells，由程序展开凸点框。
    verso = by_original["第01页_+verso.png"]
    verso["cells"] = [{"box": cell_box, "mask": 1 | 8}]
    # 第 2 页正面：只给 dots，直接使用凸点框标注。
    page2 = by_original["第02页_+recto.png"]
    page2["dots"] = expected_boxes[:2]
    annotations_path = raw_dir / "annotations.json"
    write_json(annotations_path, template)

    summary = build_selfshot_dataset("my_selfshot")
    assert summary["samples"] == 3
    assert summary["cells"] == 2
    assert summary["dots"] == 3 + 2 + 2
    assert summary["counts"] == {
        "train": {"samples": 1, "objects": 2},
        "val": {"samples": 2, "objects": 5},
    }
    assert summary["pages"] == {"page01": "val", "page02": "train"}
    assert summary["unannotated"] == 0
    backside = summary["backside"]
    assert backside["page_pairs"] == 1
    assert backside["checked_samples"] == 2

    output = processed_dir("my_selfshot")
    manifest_rows = read_jsonl(output / "manifest.jsonl")
    assert len(manifest_rows) == 3
    for row in manifest_rows:
        assert all(obj["cls"] == "dot" for obj in row["objects"])
    split = read_json(output / "split.json")
    assert split["method"] == "manual"
    assert split["pages"] == {"page01": "val", "page02": "train"}
    derive = read_json(output / "derive.json")
    assert derive["unannotated"] == 0
    assert derive["backside"]["page_pairs"] == 1
    report = check_dots_dataset("my_selfshot")
    assert report["errors"] == []
    assert report["samples"] == 3
    assert report["dots_expected"] == 7
    assert report["yolo_labels"] == 7
    assert report["page_leakage"] == []
    assert report["backside"]["page_pairs"] == 1


def test_selfshot_build_reports_missing_and_extra_dots_hint(
    tmp_path: Path, workspace: Path
) -> None:
    """dots 与 cells 不一致时同时指出漏点槽位与多余凸点，并且不写出派生数据集。"""
    photos = tmp_path / "photos"
    _write_image(photos / "第01页_+recto.png")
    import_selfshot(photos, "broken_selfshot")
    raw_dir = get_workspace() / "data" / "raw" / "selfshot" / "broken_selfshot"
    template = read_json(raw_dir / "annotations.template.json")
    item = template["annotations"][0]
    cell_box = [40.0, 40.0, 140.0, 200.0]
    slots = cell_dot_slots(cell_box, 3)
    # 只标注点 1，漏掉点 2；另外在远处多标一个凸点。
    item["cells"] = [{"box": cell_box, "mask": 3}]
    item["dots"] = [slots[0]["box"], [200.0, 250.0, 220.0, 270.0]]
    write_json(raw_dir / "annotations.json", template)
    with pytest.raises(DotsDataError) as exc_info:
        build_selfshot_dataset("broken_selfshot")
    message = str(exc_info.value)
    assert "自拍标注检查未通过，共 1 个问题" in message
    assert "疑似漏点 1 处" in message
    assert "槽位 2" in message
    assert "1 个 dots 凸点未匹配到 cells 的凸起槽位" in message
    assert not processed_dir("broken_selfshot").exists()


def test_selfshot_build_collects_annotation_errors(tmp_path: Path, workspace: Path) -> None:
    """一次汇总多种标注问题：空标注、未知页、非法掩码、框越界与重复样本。"""
    photos = _make_photo_dir(tmp_path)
    import_selfshot(photos, "bad_selfshot")
    raw_dir = get_workspace() / "data" / "raw" / "selfshot" / "bad_selfshot"
    template = read_json(raw_dir / "annotations.template.json")
    first, second, third = template["annotations"]
    first["page"] = "page01"
    first["dots"] = []
    first["cells"] = []
    second["page"] = "unknown_page"
    second["cells"] = [{"box": [40, 40, 140, 200], "mask": 64}]
    third["page"] = "page02"
    third["cells"] = []
    third["dots"] = [[200.0, 250.0, 500.0, 270.0]]
    write_json(raw_dir / "annotations.json", template)
    with pytest.raises(DotsDataError) as exc_info:
        build_selfshot_dataset("bad_selfshot")
    message = str(exc_info.value)
    assert "共 3 个问题" in message
    assert "没有任何标注" in message
    assert "page='unknown_page' 未出现在 splits 中" in message
    assert "超出图片范围" in message
    assert not processed_dir("bad_selfshot").exists()

    # 页有效但掩码非法：单独报出非法掩码，不静默改成合法值。
    second["page"] = "page01"
    template["annotations"] = [second]
    write_json(raw_dir / "annotations.json", template)
    with pytest.raises(DotsDataError, match="mask 必须是 1–63 的整数"):
        build_selfshot_dataset("bad_selfshot")

    # 框越界：按像素坐标检查并报出越界框。
    third["dots"] = [[200.0, 250.0, 500.0, 270.0]]
    third["cells"] = []
    template["annotations"] = [third]
    write_json(raw_dir / "annotations.json", template)
    with pytest.raises(DotsDataError, match="超出图片范围"):
        build_selfshot_dataset("bad_selfshot")

    # 重复标注：同一图片 id 出现两次必须报错，不重复写入样本。
    third["dots"] = [[60.0, 60.0, 80.0, 80.0]]
    duplicate = dict(third)
    template["annotations"] = [third, duplicate]
    write_json(raw_dir / "annotations.json", template)
    with pytest.raises(DotsDataError, match="重复标注"):
        build_selfshot_dataset("bad_selfshot")
    assert not processed_dir("bad_selfshot").exists()


def test_selfshot_build_rejects_invalid_split_and_missing_annotations(
    tmp_path: Path, workspace: Path
) -> None:
    """splits 值不在 train/val/test 或缺少 annotations.json 时给出可操作提示。"""
    photos = tmp_path / "photos"
    _write_image(photos / "第01页_+recto.png")
    import_selfshot(photos, "split_selfshot")
    raw_dir = get_workspace() / "data" / "raw" / "selfshot" / "split_selfshot"
    with pytest.raises(DotsDataError, match="找不到自拍标注文件"):
        build_selfshot_dataset("split_selfshot")
    template = read_json(raw_dir / "annotations.template.json")
    template["splits"] = {"page01": "validation"}
    write_json(raw_dir / "annotations.json", template)
    with pytest.raises(DotsDataError, match="不在 \\['train', 'val', 'test'\\] 中"):
        build_selfshot_dataset("split_selfshot")

    # 未导入的自拍数据集应直接提示先导入，而不是创建空目录。
    with pytest.raises(DotsDataError, match="未找到自拍数据集"):
        build_selfshot_dataset("not_imported")
    with pytest.raises(DotsDataError, match="标注模板已存在"):
        write_selfshot_annotation_template("split_selfshot")
