"""训练配置的解析、默认值与领域安全校验。"""

from __future__ import annotations

import pytest

from odplatform.common.errors import ConfigError, InvalidNameError
from odplatform.common.fileio import write_yaml
from odplatform.train.config import AUGMENT_DEFAULTS, load_train_config, parse_train_config


def _valid(**changes):
    """一份最小合法配置；测试只改自己关心的字段。"""
    data = {
        "name": "demo",
        "dataset": "dsbi",
        "model": "data/raw/pretrained/yolo11n.pt",
        "imgsz": 640,
        "batch": 8,
        "epochs": 30,
    }
    data.update(changes)
    return data


def _parse(**changes):
    data = _valid(**changes)
    return parse_train_config(data, name="demo", where="test.yaml")


def test_defaults_are_safe_for_braille():
    cfg = _parse()
    assert cfg.patience == 40
    assert cfg.workers == 4
    assert cfg.cache == "disk"
    assert cfg.seed == 0
    assert cfg.device == "0"
    assert cfg.max_det == 1000
    assert cfg.optimizer == "auto"
    assert cfg.nbs == 64
    assert cfg.lr0 is None
    assert cfg.verbose is False
    assert cfg.mlflow is True
    # 默认增强里方向敏感的项目都必须关闭
    assert cfg.augment["fliplr"] == 0.0
    assert cfg.augment["flipud"] == 0.0
    assert cfg.augment["copy_paste"] == 0.0
    assert cfg.augment["auto_augment"] is None
    assert set(cfg.augment) == set(AUGMENT_DEFAULTS)


def test_partial_augment_is_merged_with_defaults():
    cfg = _parse(augment={"mosaic": 0.0, "close_mosaic": 0, "scale": 0.25})
    assert cfg.augment["mosaic"] == 0.0
    assert cfg.augment["close_mosaic"] == 0
    assert cfg.augment["scale"] == 0.25
    assert cfg.augment["translate"] == AUGMENT_DEFAULTS["translate"]
    assert cfg.augment["fliplr"] == 0.0


def test_cache_false_is_allowed():
    cfg = _parse(cache=False)
    assert cfg.cache is False


def test_nbs_and_lr0_can_be_overridden():
    cfg = _parse(nbs=8, lr0=0.001)
    assert cfg.nbs == 8
    assert cfg.lr0 == 0.001


def test_mlflow_can_be_disabled():
    cfg = _parse(mlflow=False)
    assert cfg.mlflow is False


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_invalid_mlflow_value_is_rejected(value):
    with pytest.raises(ConfigError, match="mlflow"):
        _parse(mlflow=value)


def test_lr0_null_means_framework_default():
    assert _parse(lr0=None).lr0 is None


def test_device_can_be_integer_or_cpu():
    assert _parse(device=1).device == "1"
    assert _parse(device="cpu").device == "cpu"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"imgsz": 650}, "32 的倍数"),
        ({"batch": 0}, "batch"),
        ({"epochs": 1.5}, "必须是整数"),
        ({"seed": -1}, "seed"),
        ({"workers": -1}, "workers"),
        ({"patience": -1}, "patience"),
        ({"max_det": 0}, "max_det"),
        ({"name": "other"}, "不一致"),
        ({"model": ""}, "model"),
        ({"device": True}, "device"),
        ({"nbs": 0}, "nbs"),
        ({"lr0": 0}, "lr0"),
        ({"lr0": 1.5}, "lr0"),
        ({"lr0": "0.001"}, "lr0"),
        ({"cache": True}, "cache"),
        ({"cache": "ssd"}, "cache"),
        ({"verbose": "yes"}, "verbose"),
        ({"augment": {"mosaic": -0.1}}, "不能为负数"),
        ({"augment": {"mosaic": 1.5}}, "超出范围"),
        ({"augment": {"close_mosaic": 31}}, "超出范围"),
        ({"augment": {"unknown": 1.0}}, "未知配置项"),
        ({"augment": []}, "augment"),
    ],
)
def test_invalid_values_are_rejected(changes, message):
    with pytest.raises(ConfigError, match=message):
        _parse(**changes)


@pytest.mark.parametrize(
    ("augment", "message"),
    [
        ({"fliplr": 0.5}, "fliplr"),
        ({"flipud": 0.1}, "flipud"),
        ({"auto_augment": "randaugment"}, "auto_augment"),
        ({"copy_paste": 0.3}, "copy_paste"),
    ],
)
def test_orientation_destroying_augment_is_rejected_with_reason(augment, message):
    with pytest.raises(ConfigError, match=message) as info:
        _parse(augment=augment)
    assert "盲文" in (info.value.hint or "")


def test_bad_dataset_name_is_rejected():
    with pytest.raises(InvalidNameError, match="数据集名"):
        _parse(dataset="DSBI")


def test_unknown_top_level_key_suggests_close_spelling():
    data = _valid(imgszz=640)
    with pytest.raises(ConfigError, match="imgszz") as info:
        parse_train_config(data, name="demo", where="test.yaml")
    assert "imgsz" in (info.value.hint or "")


def test_missing_required_keys_are_reported():
    for key in ("name", "dataset", "model", "imgsz", "batch", "epochs"):
        data = _valid()
        del data[key]
        with pytest.raises(ConfigError, match=key):
            parse_train_config(data, name="demo", where="test.yaml")


def test_load_reads_yaml_from_workspace_configs(workspace):
    folder = workspace / "configs" / "train"
    folder.mkdir(parents=True)
    write_yaml(folder / "demo.yaml", _valid())
    cfg = load_train_config("demo")
    assert cfg.name == "demo"
    assert cfg.epochs == 30


def test_load_missing_config_lists_available(workspace):
    folder = workspace / "configs" / "train"
    folder.mkdir(parents=True)
    write_yaml(folder / "one.yaml", _valid(name="one"))
    write_yaml(folder / "two.yaml", _valid(name="two"))
    with pytest.raises(ConfigError, match="没有找到训练配置") as info:
        load_train_config("missing")
    assert "one" in (info.value.hint or "") and "two" in (info.value.hint or "")


def test_load_rejects_bad_name():
    with pytest.raises(Exception, match="训练配置名"):
        load_train_config("Bad Name")


def test_extra_train_defaults_to_empty():
    cfg = _parse()
    assert cfg.extra_train == ()
    assert cfg.as_dict()["extra_train"] == []


def test_extra_train_list_is_parsed_and_kept_as_tuple():
    cfg = _parse(extra_train=["angelina"])
    assert cfg.extra_train == ("angelina",)
    assert cfg.as_dict()["extra_train"] == ["angelina"]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("angelina", "必须是数据集名列表"),
        (1, "必须是数据集名列表"),
        (["angelina", "angelina"], "重复出现"),
        (["dsbi"], "不能包含主数据集"),
        ([""], "必须是非空字符串"),
        ([1], "必须是非空字符串"),
    ],
)
def test_invalid_extra_train_is_rejected(value, message):
    with pytest.raises(ConfigError, match=message):
        _parse(extra_train=value)
