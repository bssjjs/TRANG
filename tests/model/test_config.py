"""模型配置解析测试。"""

from pathlib import Path

import pytest

from odplatform.common.errors import InvalidNameError
from odplatform.model.config import DEFAULT_GATES, load_model_config, parse_model_config
from odplatform.model.errors import ModelError


def test_parse_defaults():
    config = parse_model_config({"dataset": "dsbi", "model": "braille-yolo"})
    assert config.dataset == "dsbi"
    assert config.model == "braille-yolo"
    assert config.source_run is None
    assert config.ensure_ok is True
    assert config.gates.min_map50 == DEFAULT_GATES["min_map50"]
    assert config.gates.min_map50_95 == DEFAULT_GATES["min_map50_95"]
    assert config.gates.min_recall == DEFAULT_GATES["min_recall"]
    assert config.aliases == {}


def test_parse_full_config():
    config = parse_model_config(
        {
            "dataset": "dsbi",
            "model": "braille-yolo",
            "source_run": "20261229-145440-8bca",
            "ensure_ok": False,
            "gates": {"min_map50": 0.4, "min_map50_95": 0.25, "min_recall": 0.6},
            "aliases": {"production": "braille-yolo", "latest": "braille-yolo"},
        }
    )
    assert config.source_run == "20261229-145440-8bca"
    assert config.ensure_ok is False
    assert config.gates.min_map50 == 0.4
    assert config.aliases == {"production": "braille-yolo", "latest": "braille-yolo"}


@pytest.mark.parametrize(
    "data, message",
    [
        ({"model": "braille-yolo"}, "缺少 dataset"),
        ({"dataset": "dsbi"}, "缺少 model"),
        ({"dataset": "dsbi", "model": "braille-yolo", "extra": 1}, "不认识的键"),
        (
            {"dataset": "dsbi", "model": "braille-yolo", "gates": {"min_map50": 2}},
            "不在",
        ),
        (
            {"dataset": "dsbi", "model": "braille-yolo", "gates": {"unknown": 0.1}},
            "不认识的键",
        ),
        (
            {"dataset": "dsbi", "model": "braille-yolo", "gates": {"min_map50": True}},
            "必须是数字",
        ),
        ({"dataset": "dsbi", "model": "braille-yolo", "ensure_ok": "yes"}, "ensure_ok"),
        (
            {"dataset": "dsbi", "model": "braille-yolo", "aliases": ["production"]},
            "aliases 必须是映射",
        ),
        (
            {"dataset": "dsbi", "model": "braille-yolo", "aliases": {"bad/name": "braille-yolo"}},
            "别名",
        ),
    ],
)
def test_parse_rejects_invalid(data, message):
    with pytest.raises((ModelError, InvalidNameError), match=message):
        parse_model_config(data)


def test_load_from_file(tmp_path: Path):
    path = tmp_path / "models.yaml"
    path.write_text(
        "dataset: dsbi\nmodel: braille-yolo\naliases:\n  production: braille-yolo\n",
        encoding="utf-8",
    )
    config = load_model_config(path)
    assert config.model == "braille-yolo"
    assert config.aliases == {"production": "braille-yolo"}


def test_load_missing_file(tmp_path: Path):
    with pytest.raises(ModelError, match="找不到模型配置"):
        load_model_config(tmp_path / "missing.yaml")
