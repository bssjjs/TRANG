"""数据质检测试：通过案例、坏图坏标签、划分与 YOLO 目录问题、类别警告、报告与命令行。"""

from collections import Counter
from pathlib import Path

import pytest
from click.testing import CliRunner

from odplatform.cli import cli
from odplatform.common.fileio import (
    read_json,
    read_jsonl,
    read_yaml,
    write_json,
    write_jsonl,
    write_yaml,
)
from odplatform.common.run import start_run
from odplatform.data.core.config import load_dataset_config
from odplatform.data.core.manifest import MANIFEST, write_manifest
from odplatform.data.core.model import Box, Obj, Sample
from odplatform.data.split.service import split_dataset
from odplatform.data.validate.errors import CheckError
from odplatform.data.validate.service import _boxes_match, check_dataset

CLASSES = ("b01", "b02")
SIZE = (64, 48)


def _label_line(index: int, box: Box, width: int, height: int) -> str:
    """把一个框写成 YOLO 的一行；测试里统一用 8 位小数，和写出器精度一致。"""
    xc = (box.x1 + box.x2) / 2 / width
    yc = (box.y1 + box.y2) / 2 / height
    bw = box.width / width
    bh = box.height / height
    return f"{index} {xc:.8f} {yc:.8f} {bw:.8f} {bh:.8f}"


def _labels(objs: tuple[Obj, ...], classes: tuple[str, ...] = CLASSES) -> str:
    """把目标元组写成 YOLO 标签文本。"""
    return "".join(_label_line(classes.index(obj.cls), obj.box, *SIZE) + "\n" for obj in objs)


def _base_entries() -> list[tuple]:
    """一份最小的干净数据集：两个类别、三种状态、训练/验证/测试各至少一张。"""
    a = (Obj("b01", Box(8, 8, 24, 24)), Obj("b02", Box(32, 16, 56, 40)))
    b = (Obj("b01", Box(8, 8, 24, 24)),)
    d = (Obj("b02", Box(16, 12, 40, 36)),)
    e = (Obj("b01", Box(8, 8, 24, 24)), Obj("b02", Box(32, 16, 56, 40)))
    return [
        ("books/a.jpg", "labeled", a, {"group": "books", "book": "book1", "page": "p1"}),
        ("books/b.jpg", "labeled", b, {"group": "books", "book": "book1", "page": "p2"}),
        ("books/c.jpg", "no_objects", (), {"group": "books", "book": "book2", "page": "p3"}),
        ("handwritten/d.jpg", "labeled", d, {"group": "handwritten", "page": "p4"}),
        ("not_braille/empty.jpg", "unlabeled", (), {"group": "not_braille", "page": "p5"}),
        ("uploaded/e.jpg", "labeled", e, {"group": "uploaded", "page": "p6"}),
    ]


def _prepared(
    workspace: Path,
    make_image,
    write_config,
    *,
    name: str = "demo",
    classes: tuple[str, ...] = CLASSES,
    entries: list[tuple] | None = None,
    raw_lists: dict[str, list[str]] | None = None,
    split: bool = True,
):
    """准备样本清单、来源追溯、源 YOLO 目录，并按 Angelina 官方清单划分。"""
    entries = _base_entries() if entries is None else entries
    processed = workspace / "data" / "processed" / name
    source = processed / "convert" / "yolo"
    samples: list[Sample] = []
    provenance: list[dict] = []
    for sample_id, status, objs, meta in entries:
        make_image(source / "images" / sample_id, size=SIZE)
        if status != "unlabeled":
            text = _labels(objs, classes) if status == "labeled" else ""
            label_path = source / "labels" / Path(sample_id).with_suffix(".txt")
            label_path.parent.mkdir(parents=True, exist_ok=True)
            label_path.write_text(text, encoding="utf-8")
        samples.append(Sample(sample_id, SIZE[0], SIZE[1], status, tuple(objs)))
        provenance.append({"id": sample_id, **meta})
    write_manifest(processed / MANIFEST, samples)
    write_jsonl(processed / "provenance.jsonl", provenance)
    classes_path = source / "classes.txt"
    classes_path.write_text("\n".join(classes) + "\n", encoding="utf-8")
    lists = raw_lists or {
        "books/train.txt": ["a.jpg"],
        "books/val.txt": ["b.jpg", "c.jpg"],
        "handwritten/train.txt": ["d.jpg"],
        "not_braille/train.txt": ["empty.jpg"],
        "uploaded/test.txt": ["e.jpg"],
    }
    raw = workspace / "data" / "raw" / name
    for relative, lines in lists.items():
        path = raw / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    write_config(
        name,
        f"name: {name}\n"
        f"source: {{format: yolo, dir: {name}}}\n"
        f"split: {{method: preset, preset: angelina}}\n"
        f"classes: [{', '.join(classes)}]\n",
    )
    cfg = load_dataset_config(name)
    if split:
        split_dataset(cfg)
    return cfg


def _check(cfg):
    """在临时工作区的运行里执行质检，返回检查结果。"""
    with start_run("data", dataset=cfg.name, command="check") as run:
        return check_dataset(cfg, run)


def test_clean_dataset_passes_and_writes_reports(workspace, make_image, write_config):
    """干净数据零错误：报告、类别统计、叠加图和拼接图都生成。"""
    cfg = _prepared(workspace, make_image, write_config)
    report = _check(cfg)
    assert report.errors == ()
    assert any(f.code == "split.group_overlap" for f in report.warnings)

    payload = read_json(report.report_json)
    assert payload["summary"]["samples"] == 6
    assert payload["summary"]["objects"] == 6
    assert payload["summary"]["statuses"] == {"labeled": 4, "no_objects": 1, "unlabeled": 1}
    assert payload["summary"]["errors"] == 0
    assert payload["classes"] == ["b01", "b02"]
    assert payload["class_counts"]["overall"] == {"b01": 3, "b02": 3}
    assert payload["splits"]["train"]["samples"] == 3
    assert payload["splits"]["val"]["samples"] == 2
    assert payload["splits"]["test"]["samples"] == 1

    markdown = report.report_md.read_text(encoding="utf-8")
    assert "结论：通过" in markdown
    assert "数据集质量报告：`demo`" in markdown
    assert len(report.overlays) == 3
    for overlay in report.overlays:
        assert overlay.is_file()
    assert report.mosaic is not None and report.mosaic.is_file()


def test_cli_check_succeeds_then_fails_with_report(workspace, make_image, write_config):
    """命令行：通过时退出码 0；有错误时退出码非 0，并指出报告位置。"""
    _prepared(workspace, make_image, write_config)
    good = CliRunner().invoke(cli, ["data", "check", "demo"])
    assert good.exit_code == 0, good.stderr
    assert "数据质检通过：demo" in good.stdout
    assert "report.md" in good.stdout

    label = workspace / "data" / "processed" / "demo" / "yolo" / "labels" / "train"
    (label / "handwritten" / "d.txt").unlink()
    bad = CliRunner().invoke(cli, ["data", "check", "demo"])
    assert bad.exit_code != 0
    assert "数据质检发现" in bad.stderr
    assert "report.md" in bad.stderr


def test_image_and_label_file_problems(workspace, make_image, write_config):
    """坏图、尺寸不符、过小图、缺图缺标签、空标签和多出文件都会被报出。"""
    cfg = _prepared(workspace, make_image, write_config)
    yolo = workspace / "data" / "processed" / "demo" / "yolo"
    (yolo / "images" / "train" / "books" / "a.jpg").write_bytes(b"not an image")
    make_image(yolo / "images" / "val" / "books" / "b.jpg", size=(32, 24))
    (yolo / "labels" / "train" / "handwritten" / "d.txt").unlink()
    (yolo / "images" / "train" / "handwritten" / "d.jpg").unlink()
    (yolo / "labels" / "test" / "uploaded" / "e.txt").write_text("", encoding="utf-8")
    make_image(yolo / "images" / "train" / "ghost.jpg")
    (yolo / "labels" / "train" / "ghost.txt").write_text("", encoding="utf-8")

    report = _check(cfg)
    codes = {f.code for f in report.errors}
    assert {
        "image.unreadable",
        "image.dimensions",
        "image.too_small",
        "yolo.missing_image",
        "yolo.missing_label",
        "label.missing",
        "label.empty",
        "label.inconsistent",
        "yolo.extra_file",
    } <= codes


def test_label_content_problems(workspace, make_image, write_config):
    """坏格式、未知类别、越界、重复、清单不一致和给未标注样本放标签都会被报出。"""
    cfg = _prepared(workspace, make_image, write_config)
    labels = workspace / "data" / "processed" / "demo" / "yolo" / "labels"
    (labels / "train" / "books" / "a.txt").write_text("0 0.25 0.5\n", encoding="utf-8")
    (labels / "val" / "books" / "b.txt").write_text(
        "9 0.25 0.33333333 0.25 0.33333333\n", encoding="utf-8"
    )
    (labels / "train" / "handwritten" / "d.txt").write_text(
        "0 1.2 0.5 0.25 0.25\n" * 2, encoding="utf-8"
    )
    (labels / "test" / "uploaded" / "e.txt").write_text(
        "0 0.25 0.33333333 0.25 0.33333333\n1 0.5 0.5 0.125 0.125\n", encoding="utf-8"
    )
    (labels / "train" / "books" / "c.txt").write_text(
        "0 0.25 0.33333333 0.25 0.33333333\n", encoding="utf-8"
    )
    empty_label = labels / "train" / "not_braille" / "empty.txt"
    empty_label.parent.mkdir(parents=True, exist_ok=True)
    empty_label.write_text("", encoding="utf-8")

    report = _check(cfg)
    errors = Counter(f.code for f in report.errors)
    for code in (
        "label.malformed",
        "label.unknown_class",
        "label.out_of_bounds",
        "label.duplicate",
        "label.inconsistent",
        "label.unexpected",
    ):
        assert errors[code] >= 1, (code, errors)


def test_class_and_distribution_warnings(workspace, make_image, write_config):
    """缺失类别、训练未见类别、不均衡、训练罕见类、小目标、未标注都给警告，且不误报错误。"""
    classes = ("b01", "b02", "b03", "b04")
    small_b01 = tuple(Obj("b01", Box(4 + 8 * i, 4, 8 + 8 * i, 8)) for i in range(3))
    a_objs = (*small_b01, Obj("b02", Box(32, 16, 56, 40)))
    b_objs = tuple(Obj("b01", Box(x, 24, x + 4, 28)) for x in (4, 12, 20, 28, 36, 44, 52, 58))
    entries = [
        ("books/a.jpg", "labeled", a_objs, {"group": "books", "book": "b1", "page": "p1"}),
        ("books/b.jpg", "labeled", b_objs, {"group": "books", "book": "b2", "page": "p2"}),
        ("books/u.jpg", "unlabeled", (), {"group": "books", "book": "b3", "page": "p3"}),
        ("handwritten/v.jpg", "no_objects", (), {"group": "handwritten", "page": "p4"}),
        (
            "uploaded/c.jpg",
            "labeled",
            (Obj("b04", Box(16, 12, 40, 36)),),
            {"group": "uploaded", "page": "p5"},
        ),
    ]
    raw_lists = {
        "books/train.txt": ["a.jpg", "b.jpg", "u.jpg"],
        "books/val.txt": [],
        "handwritten/train.txt": [],
        "handwritten/val.txt": ["v.jpg"],
        "not_braille/train.txt": [],
        "uploaded/test.txt": ["c.jpg"],
    }
    cfg = _prepared(
        workspace,
        make_image,
        write_config,
        classes=classes,
        entries=entries,
        raw_lists=raw_lists,
    )
    report = _check(cfg)
    assert report.errors == ()
    codes = {f.code for f in report.warnings}
    assert {
        "classes.missing",
        "classes.unseen_in_train",
        "classes.imbalance",
        "classes.rare_train",
        "label.small_targets",
        "data.unlabeled",
    } <= codes
    assert any("b03" in f.message for f in report.warnings if f.code == "classes.missing")
    assert any("b04" in f.message for f in report.warnings if f.code == "classes.unseen_in_train")


def test_boxes_match_uses_nearest_unmatched_box():
    """相邻小框的坐标只差万分之一时，匹配不依赖排序，不会把两个框错配。"""
    expected = [
        ("b01", 10.0, 10.0, 20.0, 30.0),
        ("b01", 10.00005, 30.0, 20.0, 45.0),
    ]
    actual = [
        ("b01", 9.99999, 30.0, 20.0, 45.0),
        ("b01", 10.0, 10.0, 20.0, 30.0),
    ]
    assert _boxes_match(expected, actual)
    assert not _boxes_match(expected, [actual[0], ("b01", 10.0, 10.0, 20.0, 31.0)])
    assert not _boxes_match(expected, [*actual, actual[1]])
    assert not _boxes_match(expected, [("b02", *actual[0][1:]), actual[1]])


def test_split_record_problems_are_errors(workspace, make_image, write_config):
    """划分重复/漏样本、清单被改、计数不符、类别表不符都会报错。"""
    cfg = _prepared(workspace, make_image, write_config)
    path = workspace / "data" / "processed" / "demo" / "split.json"
    data = read_json(path)
    data["assignments"]["val"].remove("books/b.jpg")
    data["assignments"]["val"].append("books/a.jpg")
    data["manifest_sha256"] = "0" * 64
    data["counts"]["test"]["samples"] = 99
    data["classes"]["train"] = {}
    write_json(path, data)

    report = _check(cfg)
    codes = {f.code for f in report.errors}
    assert {
        "split.coverage",
        "split.manifest_mismatch",
        "split.counts",
        "split.classes",
    } <= codes


def test_page_leak_is_an_error(workspace, make_image, write_config):
    """同一页的两张图被分到不同集合时单独报 split.page_leak。"""
    cfg = _prepared(workspace, make_image, write_config)
    prov_path = workspace / "data" / "processed" / "demo" / "provenance.jsonl"
    rows = read_jsonl(prov_path)
    for row in rows:
        if row["id"] == "uploaded/e.jpg":
            row["book"] = "book1"
            row["page"] = "p1"
    write_jsonl(prov_path, rows)
    split_path = workspace / "data" / "processed" / "demo" / "split.json"
    data = read_json(split_path)
    data["assignments"]["test"].remove("uploaded/e.jpg")
    data["assignments"]["val"].append("uploaded/e.jpg")
    write_json(split_path, data)

    report = _check(cfg)
    leaks = [f for f in report.errors if f.code == "split.page_leak"]
    assert len(leaks) == 1
    assert "book1/p1" in leaks[0].message


def test_yolo_files_and_data_yaml_problems(workspace, make_image, write_config):
    """data.yaml 各项、缺图缺标签、多余文件、未标注样本的标签都会被报出。"""
    cfg = _prepared(workspace, make_image, write_config)
    yolo = workspace / "data" / "processed" / "demo" / "yolo"
    data = read_yaml(yolo / "data.yaml")
    data["path"] = "/definitely/elsewhere"
    data["names"] = ["b01"]
    data["nc"] = 99
    data.pop("val")
    write_yaml(yolo / "data.yaml", data)
    (yolo / "images" / "val" / "books" / "b.jpg").unlink()
    (yolo / "labels" / "test" / "uploaded" / "e.txt").unlink()
    make_image(yolo / "images" / "extra" / "stray.jpg")
    empty_label = yolo / "labels" / "train" / "not_braille" / "empty.txt"
    empty_label.parent.mkdir(parents=True, exist_ok=True)
    empty_label.write_text("", encoding="utf-8")

    report = _check(cfg)
    errors = Counter(f.code for f in report.errors)
    assert errors["yolo.data_yaml"] >= 4
    assert errors["yolo.missing_image"] == 1
    assert errors["yolo.missing_label"] == 1
    assert errors["yolo.extra_file"] >= 2
    assert errors["label.unexpected"] == 1
    assert errors["label.missing"] == 1


def test_check_requires_converted_and_split_products(workspace, make_image, write_config):
    """缺少转换或划分产物时直接说明先执行哪条命令。"""
    write_config(
        "demo",
        "name: demo\nsource: {format: yolo, dir: demo}\n"
        "split: {method: preset, preset: angelina}\nclasses: [b01]\n",
    )
    cfg = load_dataset_config("demo")
    with pytest.raises(CheckError, match="质检需要的产物") as info:
        _check(cfg)
    assert "data convert" in info.value.hint

    cfg = _prepared(workspace, make_image, write_config, name="demo2", split=False)
    with pytest.raises(CheckError, match="质检需要的产物") as info:
        _check(cfg)
    assert "data split" in info.value.hint
