"""DSBI 读取器：方阵网格换算、盲符编码、空标注/缺失标注、忽略文件、来源追溯与坏文件提示。"""

import json
import logging

import pytest

from odplatform.data.convert.registry import READERS
from odplatform.data.convert.service import convert_dataset
from odplatform.data.core.config import load_dataset_config
from odplatform.data.core.errors import AnnotationError
from odplatform.data.core.model import Box, Obj


def dsbi_text(
    rows,
    *,
    angle=1.5,
    vertical=(0, 10, 20, 30, 40, 50),
    horizontal=(0, 10, 20, 30, 40, 50, 60, 70, 80),
):
    """拼一份 DSBI 标注：第一行倾角，第二行竖线，第三行横线，后面每行 8 个整数。"""
    lines = [str(angle), " ".join(str(v) for v in vertical), " ".join(str(v) for v in horizontal)]
    lines.extend(" ".join(str(v) for v in row) for row in rows)
    return "\n".join(lines) + "\n"


def lay_side(root, relative, text, make_image, *, size=(64, 48)):
    """放一张侧面图和它的标注。"""
    make_image(root / relative, size=size)
    (root / relative).with_suffix(".txt").write_text(text, encoding="utf-8")


def test_recto_verso_are_read_and_base_page_and_other_files_are_ignored(tmp_path, make_image):
    """只读 +recto/+verso 侧面图；整页图、figures 目录和根目录说明 txt 都不算样本。"""
    root = tmp_path / "raw"
    make_image(root / "Massage" / "M+1.jpg", size=(64, 48))
    make_image(root / "figures" / "preview.jpg", size=(64, 48))
    (root / "M+7-盲文.txt").write_text("说明文件", encoding="utf-8")
    lay_side(root, "Massage/M+1+recto.jpg", dsbi_text([[2, 2, 1, 1, 0, 1, 1, 0]]), make_image)
    lay_side(root, "Massage/M+1+verso.jpg", dsbi_text([[1, 1, 1, 0, 0, 0, 0, 0]]), make_image)
    source = READERS.get("dsbi")(root)
    assert [s.id for s in source.samples] == [
        "Massage/M+1+recto.jpg",
        "Massage/M+1+verso.jpg",
    ]
    assert source.samples[0].objects == (Obj("b27", Box(20, 30, 30, 50)),)
    assert source.samples[1].objects == (Obj("b01", Box(0, 0, 10, 20)),)
    assert all(s.status == "labeled" for s in source.samples)
    provenance = source.provenance["Massage/M+1+recto.jpg"]
    assert provenance["book"] == "Massage"
    assert provenance["page"] == "M+1"
    assert provenance["side"] == "recto"
    assert provenance["annotation"] == "Massage/M+1+recto.txt"
    assert provenance["annotation_state"] == "labeled"
    assert provenance["skew_angle_deg"] == 1.5
    assert provenance["grid_rows"] == 3
    assert provenance["grid_cols"] == 3
    assert provenance["raw_cells"] == 1
    assert provenance["skipped_empty_masks"] == 0
    assert provenance["objects"] == 1


def test_empty_annotation_is_no_objects_and_provenance_says_empty(tmp_path, make_image):
    """标注文件为空：不是缺标注，而是确认这一面没有盲符。"""
    root = tmp_path / "raw"
    lay_side(root, "Massage/M+1+recto.jpg", "", make_image)
    [sample] = READERS.get("dsbi")(root).samples
    assert sample.status == "no_objects"
    assert sample.objects == ()


def test_only_empty_mask_rows_are_skipped(tmp_path, make_image):
    """空盲符（mask=0）不是类别：跳过并在追溯信息里计数。"""
    root = tmp_path / "raw"
    rows = [[1, 1, 0, 0, 0, 0, 0, 0], [2, 2, 1, 1, 0, 1, 1, 0]]
    lay_side(root, "Massage/M+1+recto.jpg", dsbi_text(rows), make_image)
    source = READERS.get("dsbi")(root)
    [sample] = source.samples
    assert sample.objects == (Obj("b27", Box(20, 30, 30, 50)),)
    provenance = source.provenance[sample.id]
    assert provenance["raw_cells"] == 2
    assert provenance["skipped_empty_masks"] == 1
    assert provenance["objects"] == 1


def test_annotation_with_only_empty_mask_rows_is_no_objects(tmp_path, make_image):
    """所有行都是空盲符：样本是无目标，但仍保留了标注信息。"""
    root = tmp_path / "raw"
    lay_side(root, "Massage/M+1+recto.jpg", dsbi_text([[1, 1, 0, 0, 0, 0, 0, 0]]), make_image)
    source = READERS.get("dsbi")(root)
    [sample] = source.samples
    assert sample.status == "no_objects"
    provenance = source.provenance[sample.id]
    assert provenance["annotation_state"] == "no_objects"
    assert provenance["raw_cells"] == 1
    assert provenance["skipped_empty_masks"] == 1


def test_missing_side_annotation_follows_missing_label(tmp_path, make_image):
    """侧面图没有 txt：按 missing_label 解释，并在追溯信息里标记 missing。"""
    root = tmp_path / "raw"
    make_image(root / "Massage" / "M+1+recto.jpg", size=(64, 48))
    read = READERS.get("dsbi")
    [sample] = read(root).samples
    assert sample.status == "unlabeled"
    provenance = read(root).provenance["Massage/M+1+recto.jpg"]
    assert provenance["annotation"] is None
    assert provenance["annotation_state"] == "missing"
    assert provenance["objects"] == 0
    [sample] = read(root, missing_label="no_objects").samples
    assert sample.status == "no_objects"


def test_dataset_without_any_side_image_is_an_error(tmp_path, make_image):
    """只有整页图，没有 +recto/+verso 侧面图：报错并说清需要什么。"""
    root = tmp_path / "raw"
    make_image(root / "Massage" / "M+1.jpg", size=(64, 48))
    with pytest.raises(AnnotationError, match=r"\+recto|\+verso") as info:
        READERS.get("dsbi")(root)
    assert "没有找到 DSBI 的侧面图" in info.value.message


def test_side_annotation_without_matching_image_is_an_error(tmp_path, make_image):
    """有标注 txt 却一张都对不上：报错并列出目录里有多少个 .txt。"""
    root = tmp_path / "raw"
    make_image(root / "Massage" / "M+1+recto.jpg", size=(64, 48))
    (root / "Massage" / "M+9+recto.txt").write_text(
        dsbi_text([[1, 1, 1, 0, 0, 0, 0, 0]]), encoding="utf-8"
    )
    with pytest.raises(AnnotationError, match=r"1 个 \.txt") as info:
        READERS.get("dsbi")(root)
    assert "没有一张对得上" in info.value.message


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("1.5\n0 10 20 30\n", "至少要有三行"),
        ("abc\n0 10 20 30 40 50\n0 10 20 30 40 50 60 70 80\n", "第 1 行"),
        ("1\n0 10 20 30 40 x\n0 10 20 30 40 50 60 70 80\n", "第 2 行"),
        ("1\n0 10 20 30 40 50\n0 10 20 30 40 50 60 70\n", "第 3 行"),
        (
            "1\n10 0 20 30 40 50\n0 10 20 30 40 50 60 70 80\n",
            "递增",
        ),
        (
            "1\n0 10 20 30 40 50\n0 20 10 30 40 50 60 70 80\n",
            "递增",
        ),
        (
            dsbi_text([[2, 2, 1, 1, 0, 1]]),
            "8 个数",
        ),
        (
            dsbi_text([[2, 2, 1, 1, 0, 1, 1.5, 0]]),
            "第 4 行",
        ),
        (
            dsbi_text([[4, 2, 1, 1, 0, 1, 1, 0]]),
            "超出网格",
        ),
        (
            dsbi_text([[2, 2, 2, 1, 0, 1, 1, 0]]),
            "只能是 0 或 1",
        ),
    ],
)
def test_broken_annotations_report_file_and_line(tmp_path, make_image, text, match):
    """各种写错的标注都报 AnnotationError，信息里带文件名和行号。"""
    root = tmp_path / "raw"
    lay_side(root, "Massage/M+1+recto.jpg", text, make_image)
    with pytest.raises(AnnotationError, match=match) as info:
        READERS.get("dsbi")(root)
    assert "M+1+recto.txt" in info.value.message
    if match != "至少要有三行":
        assert "第" in info.value.message


def test_convert_dataset_writes_provenance_jsonl(workspace, write_config, make_image):
    """odp data convert 除了样本清单，还写出逐样本的 provenance.jsonl。"""
    raw = workspace / "data" / "raw" / "dsbi"
    lay_side(raw, "Massage/M+1+recto.jpg", dsbi_text([[2, 2, 1, 1, 0, 1, 1, 0]]), make_image)
    write_config(
        "dsbi_demo",
        "name: dsbi_demo\nsource: {format: dsbi, dir: dsbi}\nclasses: [b27]\n",
    )
    result = convert_dataset(load_dataset_config("dsbi_demo"), "yolo")
    provenance_path = workspace / "data" / "processed" / "dsbi_demo" / "provenance.jsonl"
    assert result.provenance == provenance_path
    lines = provenance_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["id"] == "Massage/M+1+recto.jpg"
    assert record["page"] == "M+1"
    assert record["side"] == "recto"
    assert record["annotation_state"] == "labeled"
    assert record["objects"] == 1


def test_orphan_txt_does_not_stop_reading(tmp_path, make_image, caplog):
    """只要还有能配对的侧面标注，多出来的 txt 只提醒，不阻止读取。"""
    root = tmp_path / "raw"
    lay_side(root, "Massage/M+1+recto.jpg", dsbi_text([[1, 1, 1, 0, 0, 0, 0, 0]]), make_image)
    (root / "Massage" / "M+9+recto.txt").write_text(
        dsbi_text([[1, 1, 1, 0, 0, 0, 0, 0]]), encoding="utf-8"
    )
    with caplog.at_level(logging.WARNING):
        source = READERS.get("dsbi")(root)
    assert [s.id for s in source.samples] == ["Massage/M+1+recto.jpg"]
    assert "没找到对应图片" in caplog.text
