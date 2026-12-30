"""数据质检跨样本重复图片测试：同图同标警告、同图异标冲突、统计与报告输出。"""

import hashlib
from collections import Counter
from pathlib import Path

from odplatform.common.fileio import read_json, write_json, write_jsonl, write_yaml
from odplatform.common.run import start_run
from odplatform.data.core.config import load_dataset_config
from odplatform.data.core.manifest import MANIFEST, write_manifest
from odplatform.data.core.model import Box, Obj, Sample
from odplatform.data.split.service import split_dataset
from odplatform.data.validate.service import check_dataset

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
    for index, (sample_id, status, objs, meta) in enumerate(entries):
        # 每个样本在图片里画在不同位置，避免无意间制造字节完全相同的图片；
        # 需要测试跨样本重复图片的用例会自行复制图片文件。
        x = (index * 3) % 60
        y = (index // 20 * 3) % 44
        make_image(source / "images" / sample_id, size=SIZE, rect=(x, y, x + 2, y + 2))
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


def test_clean_dataset_has_no_duplicate_findings(workspace, make_image, write_config):
    """干净数据（图片内容各不相同）不报重复图片或同图异标，报告统计为零。"""
    cfg = _prepared(workspace, make_image, write_config)
    report = _check(cfg)
    assert report.errors == ()
    payload = read_json(report.report_json)
    assert payload["summary"]["errors"] == 0
    assert payload["summary"]["counts"]["image.duplicate"] == 0
    assert payload["summary"]["counts"]["label.conflict"] == 0
    assert payload["summary"]["duplicates"] == {"groups": 0, "images": 0, "conflict_groups": 0}
    markdown = report.report_md.read_text(encoding="utf-8")
    assert "结论：通过" in markdown
    assert "跨样本重复图像：重复组 0 组（涉及 0 张）" in markdown


def test_duplicate_images_same_labels_warn_but_pass(workspace, make_image, write_config):
    """同图同标（即使空白、空行和行序不同）只给 warning，报告仍然通过。"""
    cfg = _prepared(workspace, make_image, write_config)
    yolo = workspace / "data" / "processed" / "demo" / "yolo"
    (yolo / "images" / "test" / "uploaded" / "e.jpg").write_bytes(
        (yolo / "images" / "train" / "books" / "a.jpg").read_bytes()
    )
    label = yolo / "labels" / "test" / "uploaded" / "e.txt"
    lines = label.read_text(encoding="utf-8").splitlines()
    reformatted = "\n\n".join("  ".join(line.split()) for line in reversed(lines))
    label.write_text(f"\n{reformatted}\n\n", encoding="utf-8")

    report = _check(cfg)
    assert report.errors == ()
    warnings = [f for f in report.warnings if f.code == "image.duplicate"]
    assert len(warnings) == 1
    warning = warnings[0]
    assert warning.sample == "books/a.jpg"
    assert "books/a.jpg" in warning.message
    assert "uploaded/e.jpg" in warning.message
    assert "共 1 组、涉及 2 张图片" in warning.message
    assert "标注内容一致" in warning.message

    payload = read_json(report.report_json)
    assert payload["summary"]["errors"] == 0
    assert payload["summary"]["counts"]["image.duplicate"] == 1
    assert payload["summary"]["counts"]["label.conflict"] == 0
    assert payload["summary"]["duplicates"] == {"groups": 1, "images": 2, "conflict_groups": 0}
    markdown = report.report_md.read_text(encoding="utf-8")
    assert "结论：通过" in markdown
    assert "跨样本重复图像：重复组 1 组（涉及 2 张）" in markdown
    assert "同图同标警告 1 组；同图异标冲突 0 组" in markdown


def test_duplicate_images_different_labels_conflict_and_fail(workspace, make_image, write_config):
    """同图异标报 error，报告未通过，并能看到两个样本与各自的标签文件。"""
    cfg = _prepared(workspace, make_image, write_config)
    yolo = workspace / "data" / "processed" / "demo" / "yolo"
    (yolo / "images" / "val" / "books" / "b.jpg").write_bytes(
        (yolo / "images" / "train" / "books" / "a.jpg").read_bytes()
    )

    report = _check(cfg)
    conflicts = [f for f in report.errors if f.code == "label.conflict"]
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict.sample == "books/a.jpg"
    for text in (
        "同图异标冲突",
        "共 1 组、涉及 2 张图片",
        "books/a.jpg",
        "books/b.jpg",
        "labels/train/books/a.txt",
        "labels/val/books/b.txt",
    ):
        assert text in conflict.message
    assert not any(f.code == "image.duplicate" for f in report.warnings)

    payload = read_json(report.report_json)
    assert payload["summary"]["errors"] == len(report.errors) == 1
    assert payload["summary"]["counts"]["label.conflict"] == 1
    assert payload["summary"]["counts"]["image.duplicate"] == 0
    assert payload["summary"]["duplicates"] == {"groups": 1, "images": 2, "conflict_groups": 1}
    markdown = report.report_md.read_text(encoding="utf-8")
    assert "结论：未通过" in markdown
    assert "同图同标警告 0 组；同图异标冲突 1 组" in markdown


def test_different_images_with_same_labels_not_flagged(workspace, make_image, write_config):
    """不同图片即使标注内容完全相同，也不报重复或冲突。"""
    cfg = _prepared(workspace, make_image, write_config)
    yolo = workspace / "data" / "processed" / "demo" / "yolo"
    a_image = yolo / "images" / "train" / "books" / "a.jpg"
    e_image = yolo / "images" / "test" / "uploaded" / "e.jpg"
    assert a_image.read_bytes() != e_image.read_bytes()
    assert (yolo / "labels" / "train" / "books" / "a.txt").read_text(encoding="utf-8") == (
        yolo / "labels" / "test" / "uploaded" / "e.txt"
    ).read_text(encoding="utf-8")

    report = _check(cfg)
    assert report.errors == ()
    assert not any(
        f.code in {"image.duplicate", "label.conflict"} for f in (*report.errors, *report.warnings)
    )


def test_duplicate_groups_report_counts_and_indices(workspace, make_image, write_config):
    """多个重复组时，每条发现都给出总组数、涉及图片数和当前组序号。"""
    cfg = _prepared(workspace, make_image, write_config)
    yolo = workspace / "data" / "processed" / "demo" / "yolo"
    # 第一组：a/e 同图同标；第二组：b/c 同图异标（b 有框，c 是无目标空标签）。
    (yolo / "images" / "test" / "uploaded" / "e.jpg").write_bytes(
        (yolo / "images" / "train" / "books" / "a.jpg").read_bytes()
    )
    (yolo / "images" / "val" / "books" / "c.jpg").write_bytes(
        (yolo / "images" / "val" / "books" / "b.jpg").read_bytes()
    )

    report = _check(cfg)
    assert len(report.errors) == 1 and report.errors[0].code == "label.conflict"
    duplicates = [f for f in report.warnings if f.code == "image.duplicate"]
    assert len(duplicates) == 1
    messages = [report.errors[0].message, duplicates[0].message]
    assert all("共 2 组、涉及 4 张图片" in message for message in messages)
    assert any("第 1/2 组" in message for message in messages)
    assert any("第 2/2 组" in message for message in messages)
    for text in (
        "books/b.jpg",
        "books/c.jpg",
        "labels/val/books/b.txt",
        "labels/val/books/c.txt",
    ):
        assert text in report.errors[0].message

    payload = read_json(report.report_json)
    assert payload["summary"]["duplicates"] == {"groups": 2, "images": 4, "conflict_groups": 1}
    assert payload["summary"]["counts"]["image.duplicate"] == 1
    assert payload["summary"]["counts"]["label.conflict"] == 1


def test_duplicate_check_single_sample_has_no_findings(workspace, make_image, write_config):
    """单样本数据不会产生重复图片或同图异标发现。"""
    entries = [
        (
            "books/only.jpg",
            "labeled",
            (Obj("b01", Box(8, 8, 24, 24)),),
            {"group": "books", "page": "p1"},
        ),
    ]
    raw_lists = {
        "books/train.txt": ["only.jpg"],
        "books/val.txt": [],
        "handwritten/train.txt": [],
        "handwritten/val.txt": [],
        "not_braille/train.txt": [],
        "uploaded/test.txt": [],
    }
    cfg = _prepared(
        workspace,
        make_image,
        write_config,
        name="single",
        classes=("b01",),
        entries=entries,
        raw_lists=raw_lists,
        split=False,
    )
    # 现有划分规则要求 val 非空，单样本无法走 split_dataset；这里直接构造
    # 等价的单样本 YOLO 目录和 split.json，验证质检本身对单样本的行为。
    processed = workspace / "data" / "processed" / "single"
    source = processed / "convert" / "yolo"
    yolo = processed / "yolo"
    for kind, suffix in (("images", ".jpg"), ("labels", ".txt")):
        source_path = source / kind / "books" / f"only{suffix}"
        target_path = yolo / kind / "train" / "books" / f"only{suffix}"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(source_path.read_bytes())
    write_yaml(
        yolo / "data.yaml",
        {
            "path": str(yolo),
            "train": "images/train",
            "val": "images/val",
            "test": "images/test",
            "nc": 1,
            "names": ["b01"],
        },
    )
    manifest_path = processed / MANIFEST
    write_json(
        processed / "split.json",
        {
            "dataset": "single",
            "method": "preset",
            "preset": "angelina",
            "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
            "assignments": {"train": ["books/only.jpg"], "val": [], "test": []},
            "counts": {
                "train": {"samples": 1, "objects": 1},
                "val": {"samples": 0, "objects": 0},
                "test": {"samples": 0, "objects": 0},
            },
            "classes": {
                "train": {"b01": 1},
                "val": {"b01": 0},
                "test": {"b01": 0},
            },
            "notes": [],
        },
    )
    report = _check(cfg)
    assert report.errors == ()
    assert not any(
        f.code in {"image.duplicate", "label.conflict"} for f in (*report.errors, *report.warnings)
    )
    payload = read_json(report.report_json)
    assert payload["summary"]["duplicates"] == {"groups": 0, "images": 0, "conflict_groups": 0}


def test_duplicate_check_skips_unavailable_labels_and_unreadable_images(
    workspace, make_image, write_config
):
    """重复组里标签缺失、畸形或图片无法读取时，只保留既有错误，不崩溃也不追加冲突。"""
    cfg = _prepared(workspace, make_image, write_config)
    yolo = workspace / "data" / "processed" / "demo" / "yolo"
    a_image = yolo / "images" / "train" / "books" / "a.jpg"
    e_image = yolo / "images" / "test" / "uploaded" / "e.jpg"
    e_label = yolo / "labels" / "test" / "uploaded" / "e.txt"
    e_image.write_bytes(a_image.read_bytes())

    e_label.unlink()
    missing = _check(cfg)
    errors = Counter(f.code for f in missing.errors)
    assert errors["label.missing"] == 1
    assert errors["yolo.missing_label"] == 1
    assert not any(
        f.code in {"image.duplicate", "label.conflict"}
        for f in (*missing.errors, *missing.warnings)
    )

    e_label.write_text("not a yolo label\n", encoding="utf-8")
    malformed = _check(cfg)
    errors = Counter(f.code for f in malformed.errors)
    assert errors["label.malformed"] == 1
    assert not any(
        f.code in {"image.duplicate", "label.conflict"}
        for f in (*malformed.errors, *malformed.warnings)
    )

    a_image.write_bytes(b"not an image")
    e_image.write_bytes(b"not an image")
    unreadable = _check(cfg)
    errors = Counter(f.code for f in unreadable.errors)
    assert errors["image.unreadable"] == 2
    assert not any(
        f.code in {"image.duplicate", "label.conflict"}
        for f in (*unreadable.errors, *unreadable.warnings)
    )
