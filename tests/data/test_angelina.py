"""Angelina 读取器：CSV 归一化标注、LabelMe JSON 回退、人工标签映射、来源追溯与坏文件提示。"""

import json
import logging

import pytest

from odplatform.data.convert.readers.angelina import human_label_to_mask
from odplatform.data.convert.registry import READERS
from odplatform.data.convert.service import convert_dataset
from odplatform.data.core.config import load_dataset_config
from odplatform.data.core.errors import AnnotationError
from odplatform.data.core.model import Box, Obj, Sample


def labelme_document(shapes, *, width=64, height=48):
    """拼一份 Angelina 风格的 LabelMe JSON 文档。"""
    return {
        "imageWidth": width,
        "imageHeight": height,
        "shapes": [
            {"label": label, "points": points, "shape_type": kind} for label, points, kind in shapes
        ],
    }


def write_json(path, document, *, encoding="utf-8"):
    """按指定编码写 JSON；真实数据里的 JSON 是 cp1251。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding=encoding)


def test_csv_normalized_boxes_become_absolute_pixels(tmp_path, make_image):
    """CSV 前四列是相对显示方向宽高的比例，最后一列是 1–63 点位模式。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    (root / "books" / "a.csv").write_text(
        "0.25;0.5;0.5;0.75;27\n0.5;0.25;0.75;0.5;1\n", encoding="utf-8"
    )
    source = READERS.get("angelina")(root)
    [sample] = source.samples
    assert sample == Sample(
        "books/a.jpg",
        64,
        48,
        "labeled",
        (Obj("b27", Box(16, 24, 32, 36)), Obj("b01", Box(32, 12, 48, 24))),
    )
    provenance = source.provenance["books/a.jpg"]
    assert provenance["group"] == "books"
    assert provenance["annotation"] == "books/a.csv"
    assert provenance["annotation_format"] == "csv"
    assert provenance["annotation_state"] == "labeled"
    assert provenance["raw_objects"] == 2
    assert provenance["objects"] == 2


def test_csv_keeps_decimal_precision_and_exif_direction(tmp_path, make_image):
    """坐标保留两位小数；竖拍照片按显示方向换算。"""
    root = tmp_path / "raw"
    make_image(root / "handwritten" / "p.jpg", size=(64, 48), orientation=6)
    (root / "handwritten" / "p.csv").write_text("0.25;0.25;0.5;0.5;3\n", encoding="utf-8")
    [sample] = READERS.get("angelina")(root).samples
    assert (sample.width, sample.height) == (48, 64)
    assert sample.objects == (Obj("b03", Box(12, 16, 24, 32)),)


def test_empty_csv_is_no_objects(tmp_path, make_image):
    """空 CSV（或只有空行）表示确认没有盲符。"""
    root = tmp_path / "raw"
    make_image(root / "not_braille" / "a.jpg", size=(64, 48))
    (root / "not_braille" / "a.csv").write_text("\n\n", encoding="utf-8")
    source = READERS.get("angelina")(root)
    [sample] = source.samples
    assert sample.status == "no_objects"
    assert sample.objects == ()
    assert source.provenance[sample.id]["annotation_state"] == "no_objects"
    assert source.provenance[sample.id]["raw_objects"] == 0


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("0.1;0.2;0.3;0.4\n", "5 列"),
        ("0.1;0.2;0.3;x;27\n", "前四列应为小数"),
        ("nan;0.2;0.3;0.4;27\n", "有限数字"),
        ("0.5;0.2;0.4;0.4;27\n", "0≤left<right≤1"),
        ("0.1;0.2;0.3;1.4;27\n", "0≤top<bottom≤1"),
        ("0.1;0.2;0.3;0.4;0\n", "1–63"),
        ("0.1;0.2;0.3;0.4;64\n", "1–63"),
        ("0.1;0.2;0.3;0.4;abc\n", "整数类别"),
    ],
)
def test_broken_csv_reports_file_and_line(tmp_path, make_image, text, match):
    """CSV 写错：报 AnnotationError，带文件名和行号。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    (root / "books" / "a.csv").write_text("0.1;0.2;0.3;0.4;27\n" + text, encoding="utf-8")
    with pytest.raises(AnnotationError, match=match) as info:
        READERS.get("angelina")(root)
    assert "books/a.csv" in info.value.message
    assert "第 2 行" in info.value.message


def test_json_fallback_with_cp1251_and_russian_label(tmp_path, make_image):
    """只有 JSON 时读 JSON；原始文件是 cp1251，俄文标签按 letters.py 表换成点位模式。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    document = labelme_document([("б", [[10, 5], [30, 25]], "rectangle")])
    write_json(root / "books" / "a.json", document, encoding="cp1251")
    source = READERS.get("angelina")(root)
    [sample] = source.samples
    assert sample == Sample("books/a.jpg", 64, 48, "labeled", (Obj("b03", Box(10, 5, 30, 25)),))
    provenance = source.provenance["books/a.jpg"]
    assert provenance["annotation"] == "books/a.json"
    assert provenance["annotation_format"] == "json"
    assert provenance["raw_objects"] == 1


@pytest.mark.parametrize(
    ("label", "name"),
    [
        ("~124", "b11"),
        ("~124~", "b11"),
        ("b63", "b63"),
        ("б", "b03"),
        ("я", "b43"),
        ("xx", "b63"),
        ("cc", "b24"),
        ("№", "b29"),
        ("&&", "b44"),
        ("<<", "b38"),
        ("1", "b01"),
    ],
)
def test_human_labels_follow_angelina_tables(label, name):
    """人工标签的俄文、英文、数字、符号、同义写法与 ~点号串都能换成类别。"""
    assert human_label_to_mask(label) == int(name[1:])


@pytest.mark.parametrize("label", ["", "  ", "@", "~", "~17", "'"])
def test_unknown_or_ambiguous_labels_are_rejected(label):
    """无法识别、点号非法或有多个含义的标签直接报错，不猜。"""
    with pytest.raises(ValueError):
        human_label_to_mask(label)


def test_utf8_json_and_numeric_tilde_label(tmp_path, make_image):
    """JSON 也可以是 UTF-8；标签支持 ~点号串。"""
    root = tmp_path / "raw"
    make_image(root / "uploaded" / "a.jpg", size=(64, 48))
    document = labelme_document([("~1245", [[10, 6], [30, 20]], "rectangle")])
    write_json(root / "uploaded" / "a.json", document)
    [sample] = READERS.get("angelina")(root).samples
    assert sample == Sample("uploaded/a.jpg", 64, 48, "labeled", (Obj("b27", Box(10, 6, 30, 20)),))


def test_json_rectangle_points_in_any_order(tmp_path, make_image):
    """LabelMe 矩形的两个点可以任意对角，取最小、最大值。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    document = labelme_document([("~12", [[30, 20], [10, 5]], "rectangle")])
    write_json(root / "books" / "a.json", document)
    [sample] = READERS.get("angelina")(root).samples
    assert sample.objects == (Obj("b03", Box(10, 5, 30, 20)),)


def test_json_boxes_follow_exif_when_declared_size_is_file_direction(tmp_path, make_image):
    """竖拍照片：JSON 声明文件方向尺寸（64×48）时，框变换到显示方向（48×64）。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "p.jpg", size=(64, 48), orientation=6)
    document = labelme_document([("~1245", [[10, 5], [30, 25]], "rectangle")], width=64, height=48)
    write_json(root / "books" / "p.json", document)
    [sample] = READERS.get("angelina")(root).samples
    assert (sample.width, sample.height) == (48, 64)
    assert sample.objects == (Obj("b27", Box(23, 10, 43, 30)),)


def test_json_declared_size_mismatch_is_an_error(tmp_path, make_image):
    """JSON 声明的尺寸和图片方向都对不上：报错并带文件名。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    document = labelme_document([("~1245", [[10, 5], [30, 25]], "rectangle")], width=30, height=40)
    write_json(root / "books" / "a.json", document)
    with pytest.raises(AnnotationError, match=r"a\.json") as info:
        READERS.get("angelina")(root)
    assert "对不上" in info.value.message


@pytest.mark.parametrize(
    "document",
    [
        {"images": []},
        labelme_document([("~1245", [[10, 5], [30, 25]], "polygon")]),
        labelme_document([("~1245", [[10, 5]], "rectangle")]),
        labelme_document([("~1245", [[10, 5], [30, 25]], "rectangle")], width="64"),
    ],
)
def test_broken_json_is_a_user_error(tmp_path, make_image, document):
    """JSON 不是 LabelMe、形状不是矩形或尺寸非法：报 AnnotationError。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    write_json(root / "books" / "a.json", document)
    with pytest.raises(AnnotationError, match=r"a\.json"):
        READERS.get("angelina")(root)


def test_broken_json_syntax_reports_file(tmp_path, make_image):
    """写坏的 JSON：报 AnnotationError 并带文件名。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    (root / "books" / "a.json").write_text("{", encoding="utf-8")
    with pytest.raises(AnnotationError, match=r"a\.json"):
        READERS.get("angelina")(root)


def test_csv_takes_precedence_over_json(tmp_path, make_image):
    """CSV 和 JSON 都在时以 CSV 为准，并在追溯信息里写明。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    (root / "books" / "a.csv").write_text("0.25;0.5;0.5;0.75;27\n", encoding="utf-8")
    write_json(
        root / "books" / "a.json",
        labelme_document([("~1", [[1, 1], [5, 5]], "rectangle")]),
    )
    source = READERS.get("angelina")(root)
    [sample] = source.samples
    assert sample.objects == (Obj("b27", Box(16, 24, 32, 36)),)
    assert source.provenance[sample.id]["annotation_format"] == "csv"


def test_missing_annotation_follows_missing_label(tmp_path, make_image):
    """既没有 CSV 也没有 JSON：按 missing_label 解释，并在追溯信息里标记 missing。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    read = READERS.get("angelina")
    source = read(root)
    assert source.samples == [Sample("books/a.jpg", 64, 48, "unlabeled")]
    provenance = source.provenance["books/a.jpg"]
    assert provenance["annotation"] is None
    assert provenance["annotation_format"] is None
    assert provenance["annotation_state"] == "missing"
    [sample] = read(root, missing_label="no_objects").samples
    assert sample.status == "no_objects"


def test_wrong_format_is_an_error_not_all_unlabeled(tmp_path, make_image):
    """只有 YOLO txt、没有 CSV/JSON：报错并说出目录里有几个 .txt。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    (root / "books" / "a.txt").write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")
    with pytest.raises(AnnotationError, match=r"1 个 \.txt") as info:
        READERS.get("angelina")(root)
    assert "没有一张对得上" in info.value.message


def test_orphan_csv_only_warns_when_other_samples_are_matched(tmp_path, make_image, caplog):
    """有配上的样本时，多出来的 CSV 只提醒，不阻止读取。"""
    root = tmp_path / "raw"
    make_image(root / "books" / "a.jpg", size=(64, 48))
    (root / "books" / "a.csv").write_text("0.1;0.2;0.3;0.4;27\n", encoding="utf-8")
    (root / "books" / "ghost.csv").write_text("0.1;0.2;0.3;0.4;1\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        source = READERS.get("angelina")(root)
    assert [s.id for s in source.samples] == ["books/a.jpg"]
    assert "ghost.csv" in caplog.text


def test_convert_dataset_writes_provenance_jsonl(workspace, write_config, make_image):
    """odp data convert 把每个样本的组别、标注来源和原始数量写进 provenance.jsonl。"""
    raw = workspace / "data" / "raw" / "angelina_demo"
    make_image(raw / "books" / "a.jpg", size=(64, 48))
    (raw / "books" / "a.csv").write_text("0.25;0.5;0.5;0.75;27\n", encoding="utf-8")
    write_config(
        "angelina_demo",
        "name: angelina_demo\nsource: {format: angelina, dir: angelina_demo}\nclasses: [b27]\n",
    )
    result = convert_dataset(load_dataset_config("angelina_demo"), "yolo")
    provenance_path = workspace / "data" / "processed" / "angelina_demo" / "provenance.jsonl"
    assert result.provenance == provenance_path
    [line] = provenance_path.read_text(encoding="utf-8").splitlines()
    record = json.loads(line)
    assert record["id"] == "books/a.jpg"
    assert record["group"] == "books"
    assert record["annotation"] == "books/a.csv"
    assert record["annotation_format"] == "csv"
    assert record["annotation_state"] == "labeled"
    assert record["raw_objects"] == 1
    assert record["objects"] == 1
