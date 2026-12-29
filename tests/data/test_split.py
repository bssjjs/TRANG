"""数据划分测试：官方清单规则、页面分组、材料化输出与出错情况。"""

import hashlib
import json
from pathlib import Path

import pytest

from odplatform.common.errors import ConfigError, OdpError
from odplatform.common.fileio import read_yaml, write_jsonl
from odplatform.data.core.config import load_dataset_config, parse_dataset_config
from odplatform.data.core.manifest import MANIFEST, write_manifest
from odplatform.data.core.model import Box, Obj, Sample
from odplatform.data.split.errors import SplitError
from odplatform.data.split.presets.dsbi import VAL_PAGES
from odplatform.data.split.registry import PRESETS
from odplatform.data.split.service import split_dataset


@PRESETS.register("testleak", description="测试用：按正反面拆开同一页")
def _assign_leak(samples, provenance, raw_dir):
    """故意制造页面泄漏，用来验证服务层的分组检查。"""
    return {
        sample.id: "train" if sample.id.endswith("+recto.jpg") else "val" for sample in samples
    }, []


def _box(cls: str = "b01") -> Obj:
    """一个合法的演示框。"""
    return Obj(cls, Box(8, 8, 24, 24))


def _prepare(
    workspace: Path,
    make_image,
    write_config,
    *,
    name: str = "demo",
    preset: str = "angelina",
    classes: tuple[str, ...] = ("b01", "b02"),
    entries: list[tuple],
    raw_lists: dict[str, list[str]] | None = None,
    config_text: str | None = None,
) -> list[Sample]:
    """在临时工作区里准备样本清单、追溯清单、源 YOLO 文件和数据集配置。"""
    processed = workspace / "data" / "processed" / name
    source = processed / "convert" / "yolo"
    samples: list[Sample] = []
    provenance: list[dict] = []
    for sample_id, status, objects, meta, label in entries:
        make_image(source / "images" / sample_id, size=(64, 48))
        if label is not None:
            path = source / "labels" / Path(sample_id).with_suffix(".txt")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(label, encoding="utf-8")
        samples.append(Sample(sample_id, 64, 48, status, tuple(objects)))
        provenance.append({"id": sample_id, **meta})
    write_manifest(processed / MANIFEST, samples)
    write_jsonl(processed / "provenance.jsonl", provenance)
    (source / "classes.txt").parent.mkdir(parents=True, exist_ok=True)
    (source / "classes.txt").write_text("\n".join(classes) + "\n", encoding="utf-8")
    if raw_lists:
        raw = workspace / "data" / "raw" / name
        for relative, lines in raw_lists.items():
            path = raw / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if config_text is None:
        config_text = (
            f"name: {name}\n"
            f"source: {{format: yolo, dir: {name}}}\n"
            f"split: {{method: preset, preset: {preset}}}\n"
            f"classes: [{', '.join(classes)}]\n"
        )
    write_config(name, config_text)
    return samples


def _angelina_fixture(workspace, make_image, write_config, **overrides):
    """一份按 Angelina 官方清单组织的最小数据。"""
    entries = [
        ("books/a.jpg", "labeled", [_box("b01")], {"group": "books"}, "0 0.5 0.5 0.25 0.25\n"),
        ("books/b.jpg", "labeled", [_box("b02")], {"group": "books"}, "1 0.5 0.5 0.25 0.25\n"),
        ("books/c.jpg", "no_objects", [], {"group": "books"}, ""),
        ("not_braille/empty.jpg", "unlabeled", [], {"group": "not_braille"}, None),
        (
            "uploaded/d.jpg",
            "labeled",
            [_box("b01"), _box("b02")],
            {"group": "uploaded"},
            "0 0.5 0.5 0.25 0.25\n1 0.5 0.5 0.25 0.25\n",
        ),
    ]
    raw_lists = {
        "books/train.txt": ["a.jpg", "b.jpg"],
        "books/val.txt": ["c.jpg"],
        "not_braille/train.txt": ["empty.jpg"],
        "handwritten/train.txt": [],
        "uploaded/test.txt": ["d.jpg"],
    }
    raw_lists.update(overrides.pop("raw_lists", {}))
    return _prepare(
        workspace,
        make_image,
        write_config,
        entries=entries,
        raw_lists=raw_lists,
        **overrides,
    )


def test_angelina_split_materializes_yolo(workspace, make_image, write_config):
    """Angelina 官方清单划分后，样本数、框数、类别统计、链接和 data.yaml 都正确。"""
    _angelina_fixture(workspace, make_image, write_config)
    cfg = load_dataset_config("demo")
    result = split_dataset(cfg)

    assert result.counts == {"train": 3, "val": 1, "test": 1}
    assert result.objects == {"train": 2, "val": 0, "test": 2}
    assert result.classes["train"] == {"b01": 1, "b02": 1}
    assert result.classes["val"] == {"b01": 0, "b02": 0}
    assert result.classes["test"] == {"b01": 1, "b02": 1}
    assert (
        result.manifest_sha256
        == hashlib.sha256(
            (workspace / "data" / "processed" / "demo" / MANIFEST).read_bytes()
        ).hexdigest()
    )
    assert any("官方清单" in note for note in result.notes)

    yolo = workspace / "data" / "processed" / "demo" / "yolo"
    assert result.yolo_dir == yolo
    for split, expected in (("train", 3), ("val", 1), ("test", 1)):
        images = list((yolo / "images" / split).rglob("*.jpg"))
        labels = list((yolo / "labels" / split).rglob("*.txt"))
        assert len(images) == expected
        # unlabeled 样本只有图片、没有标签文件
        assert len(labels) == expected - (1 if split == "train" else 0)
    assert not (yolo / "labels" / "train" / "not_braille" / "empty.txt").exists()

    data = read_yaml(yolo / "data.yaml")
    assert data["path"] == yolo.resolve().as_posix()
    assert data["train"] == "images/train"
    assert data["val"] == "images/val"
    assert data["test"] == "images/test"
    assert data["names"] == ["b01", "b02"]
    assert data["nc"] == 2

    saved = json.loads(result.split_path.read_text(encoding="utf-8"))
    assert saved["dataset"] == "demo"
    assert saved["method"] == "preset"
    assert saved["preset"] == "angelina"
    assert saved["assignments"]["train"] == sorted(
        ["books/a.jpg", "books/b.jpg", "not_braille/empty.jpg"]
    )
    assert saved["assignments"]["val"] == ["books/c.jpg"]
    assert saved["assignments"]["test"] == ["uploaded/d.jpg"]
    assert saved["counts"] == {
        "train": {"samples": 3, "objects": 2},
        "val": {"samples": 1, "objects": 0},
        "test": {"samples": 1, "objects": 2},
    }

    again = split_dataset(load_dataset_config("demo"))
    assert again.split_path.read_text(encoding="utf-8") == result.split_path.read_text(
        encoding="utf-8"
    )


def _prepare_dsbi(workspace, make_image, write_config, *, name="demo", preset="dsbi"):
    """最小 DSBI 结构：6 个验证页 + 1 个训练页 + 2 个测试页，每页正反两面。"""
    val_pairs = [tuple(page.split("/")) for page in VAL_PAGES]
    train_pairs = [("Massage", "M+1"), *val_pairs]
    test_pairs = [("Massage", "M+2"), ("NewBook", "N+1")]
    entries = []
    for book, page in [*train_pairs, *test_pairs]:
        for face in ("recto", "verso"):
            entries.append(
                (
                    f"{book}/{page}+{face}.jpg",
                    "labeled",
                    [_box()],
                    {"book": book, "page": page, "face": face},
                    "0 0.5 0.5 0.25 0.25\n",
                )
            )
    raw_lists = {
        "splits/train.txt": [f"{book}\\{page}.jpg" for book, page in train_pairs],
        "splits/test.txt": [f"{book}\\{page}.jpg" for book, page in test_pairs],
    }
    return _prepare(
        workspace,
        make_image,
        write_config,
        name=name,
        preset=preset,
        classes=("b01",),
        entries=entries,
        raw_lists=raw_lists,
    )


def test_dsbi_preset_keeps_sides_of_a_page_together(workspace, make_image, write_config):
    """DSBI 训练页里留 6 页验证，同一页 recto/verso 进同一个集合。"""
    _prepare_dsbi(workspace, make_image, write_config)
    cfg = load_dataset_config("demo")
    result = split_dataset(cfg)
    assert result.counts == {"train": 2, "val": 12, "test": 4}
    assert result.objects == {"train": 2, "val": 12, "test": 4}
    saved = json.loads(result.split_path.read_text(encoding="utf-8"))
    assigned = {
        sample_id: split for split, members in saved["assignments"].items() for sample_id in members
    }
    for page in VAL_PAGES:
        assert assigned[f"{page}+recto.jpg"] == "val"
        assert assigned[f"{page}+verso.jpg"] == "val"
    assert assigned["Massage/M+1+recto.jpg"] == "train"
    assert assigned["Massage/M+1+verso.jpg"] == "train"
    assert assigned["Massage/M+2+recto.jpg"] == "test"
    assert assigned["NewBook/N+1+verso.jpg"] == "test"
    assert any("同书" in note for note in result.notes)


def test_dsbi_rejects_page_in_both_lists(workspace, make_image, write_config):
    """官方清单把同一页写进 train 和 test 时报错，并说明是哪类问题。"""
    _prepare_dsbi(workspace, make_image, write_config)
    test_list = workspace / "data" / "raw" / "demo" / "splits" / "test.txt"
    test_list.write_text(
        test_list.read_text(encoding="utf-8") + "Massage\\M+1.jpg\n", encoding="utf-8"
    )
    with pytest.raises(SplitError, match="重复"):
        split_dataset(load_dataset_config("demo"))


def test_dsbi_rejects_missing_official_page(workspace, make_image, write_config):
    """官方清单提到样本里没有的页面时报错。"""
    _prepare_dsbi(workspace, make_image, write_config)
    test_list = workspace / "data" / "raw" / "demo" / "splits" / "test.txt"
    test_list.write_text(
        test_list.read_text(encoding="utf-8") + "GhostBook/G+1.jpg\n", encoding="utf-8"
    )
    with pytest.raises(SplitError, match="找不到"):
        split_dataset(load_dataset_config("demo"))


def test_page_leakage_is_rejected(workspace, make_image, write_config):
    """服务层会拦住同一页被拆到两个集合的情况。"""
    _prepare_dsbi(workspace, make_image, write_config, preset="testleak")
    with pytest.raises(SplitError, match="不同集合"):
        split_dataset(load_dataset_config("demo"))


def test_angelina_rejects_duplicate_and_unknown_entries(workspace, make_image, write_config):
    """官方清单重复列图、列出不存在的图都会被拒绝。"""
    _angelina_fixture(workspace, make_image, write_config)
    train = workspace / "data" / "raw" / "demo" / "books" / "train.txt"
    train.write_text("a.jpg\nb.jpg\nc.jpg\n", encoding="utf-8")
    with pytest.raises(SplitError, match="两个集合"):
        split_dataset(load_dataset_config("demo"))

    train.write_text("a.jpg\nb.jpg\nghost.jpg\n", encoding="utf-8")
    with pytest.raises(SplitError, match="不在样本清单"):
        split_dataset(load_dataset_config("demo"))


def test_angelina_rejects_image_missing_from_lists(workspace, make_image, write_config):
    """样本清单里的图没有被任何官方清单收录时报错。"""
    _angelina_fixture(workspace, make_image, write_config)
    val = workspace / "data" / "raw" / "demo" / "books" / "val.txt"
    val.write_text("", encoding="utf-8")
    with pytest.raises(SplitError, match="不在任何官方清单"):
        split_dataset(load_dataset_config("demo"))


def test_split_requires_config_section(workspace, write_config):
    """没有 split 段时明确提示怎么加。"""
    write_config("demo", "name: demo\nsource: {format: yolo, dir: demo}\nclasses: [b01]\n")
    with pytest.raises(SplitError, match="split"):
        split_dataset(load_dataset_config("demo"))


def test_split_requires_manifest_and_provenance(workspace, write_config):
    """缺少样本清单或追溯清单时提示先转换。"""
    write_config(
        "demo",
        "name: demo\nsource: {format: yolo, dir: demo}\n"
        "split: {method: preset, preset: angelina}\nclasses: [b01]\n",
    )
    with pytest.raises(SplitError, match="样本清单"):
        split_dataset(load_dataset_config("demo"))

    processed = workspace / "data" / "processed" / "demo"
    processed.mkdir(parents=True, exist_ok=True)
    (processed / MANIFEST).write_text(
        json.dumps(
            {
                "id": "books/a.jpg",
                "width": 64,
                "height": 48,
                "status": "labeled",
                "objects": [],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(SplitError, match="来源追溯"):
        split_dataset(load_dataset_config("demo"))


def test_split_requires_matching_classes(workspace, make_image, write_config):
    """配置里的类别表与源 YOLO 的 classes.txt 不一致时报错。"""
    _angelina_fixture(workspace, make_image, write_config)
    classes = workspace / "data" / "processed" / "demo" / "convert" / "yolo" / "classes.txt"
    classes.write_text("b01\nb03\n", encoding="utf-8")
    with pytest.raises(SplitError, match="类别表"):
        split_dataset(load_dataset_config("demo"))


def test_split_requires_source_label_file(workspace, make_image, write_config):
    """已标注样本的源标签文件丢失时不能悄悄当成无目标。"""
    _angelina_fixture(workspace, make_image, write_config)
    label = (
        workspace
        / "data"
        / "processed"
        / "demo"
        / "convert"
        / "yolo"
        / "labels"
        / "books"
        / "a.txt"
    )
    label.unlink()
    with pytest.raises(SplitError, match="标注文件"):
        split_dataset(load_dataset_config("demo"))


def test_split_config_is_validated():
    """配置解析：合法 split 段可读，preset 方法缺方案名、字段写错都会报 ConfigError。"""
    base = {"name": "demo", "source": {"format": "yolo", "dir": "demo"}, "classes": ["b01"]}
    cfg = parse_dataset_config(
        {**base, "split": {"method": "preset", "preset": "dsbi"}}, name="demo", where="demo"
    )
    assert cfg.split is not None
    assert (cfg.split.method, cfg.split.preset) == ("preset", "dsbi")
    with pytest.raises(ConfigError, match="preset"):
        parse_dataset_config({**base, "split": {"method": "preset"}}, name="demo", where="demo")
    with pytest.raises(ConfigError, match=r"split\.ratio"):
        parse_dataset_config({**base, "split": {"ratio": 0.8}}, name="demo", where="demo")


def test_unknown_split_method_is_reported(workspace, write_config):
    """登记表里没有的方法名由注册表报错，并列出可选方法。"""
    write_config(
        "demo",
        "name: demo\nsource: {format: yolo, dir: demo}\nsplit: {method: nope}\nclasses: [b01]\n",
    )
    with pytest.raises(OdpError, match="nope"):
        split_dataset(load_dataset_config("demo"))
