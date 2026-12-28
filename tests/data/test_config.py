"""数据集配置：人写的文件，程序只读；错误信息带“文件 › 字段”的位置和改法。"""

import pytest

from odplatform.common.errors import ConfigError
from odplatform.data.core.config import load_dataset_config, parse_dataset_config

GOOD = """\
name: helmet
source:
  format: voc
  dir: helmet
classes: [helmet, head]
display_names: {helmet: 已戴安全帽}
"""


def parse(**changes):
    """在一份正确的配置上改几项再校验。"""
    data = {
        "name": "helmet",
        "source": {"format": "voc", "dir": "helmet"},
        "classes": ["helmet", "head"],
    }
    data.update(changes)
    return parse_dataset_config(data, name="helmet", where="configs/datasets/helmet.yaml")


def test_load_a_valid_config(write_config):
    """正确的配置读成 DatasetConfig；missing_label 默认是 unlabeled。"""
    write_config("helmet", GOOD)
    cfg = load_dataset_config("helmet")
    assert cfg.classes == ("helmet", "head")
    assert (cfg.source.format, cfg.source.dir, cfg.source.missing_label) == (
        "voc",
        "helmet",
        "unlabeled",
    )
    assert cfg.display_names == {"helmet": "已戴安全帽"}


def test_missing_file_says_where(workspace):
    """配置文件不存在：说明应该在哪里，并给出提示。"""
    with pytest.raises(ConfigError) as info:
        load_dataset_config("helmet")
    assert "configs/datasets/helmet.yaml" in info.value.message
    assert info.value.hint


def test_unknown_key_suggests_the_right_one():
    """拼错的字段名：报出“文件 › 字段”，并提示最相近的正确写法。"""
    with pytest.raises(ConfigError) as info:
        parse(clases=["helmet"])
    assert info.value.message.startswith("configs/datasets/helmet.yaml › clases：")
    assert "是不是想写 classes" in info.value.hint


def test_unknown_source_key_suggests_the_right_one():
    """source 段里的字段名也一样检查。"""
    with pytest.raises(ConfigError) as info:
        parse(source={"fromat": "voc", "dir": "helmet"})
    assert "source.fromat" in info.value.message
    assert "是不是想写 format" in info.value.hint


def test_name_must_match_file():
    """name 必须与文件名一致。"""
    with pytest.raises(ConfigError, match="不一致"):
        parse(name="hat")


def test_missing_label_must_be_known():
    """missing_label 只能是 unlabeled 或 no_objects，写错时提示相近的值。"""
    with pytest.raises(ConfigError) as info:
        parse(source={"format": "voc", "dir": "helmet", "missing_label": "no_object"})
    assert "是不是想写 no_objects" in info.value.hint


@pytest.mark.parametrize("classes", [[], ["helmet", "helmet"], ["helmet", 3], "helmet"])
def test_classes_must_be_a_list_of_unique_names(classes):
    """类别表必须是非空的列表，类别名是非空的文字且不重复。"""
    with pytest.raises(ConfigError):
        parse(classes=classes)


def test_display_names_must_refer_to_classes():
    """显示名只能给类别表里的类别。"""
    with pytest.raises(ConfigError, match="类别表里没有"):
        parse(display_names={"person": "人"})


def test_task_is_optional_and_checked():
    """不写 task 就是检测；写错时提示最相近的写法。"""
    data = {"name": "d", "source": {"format": "yolo", "dir": "d"}, "classes": ["a"]}
    assert parse_dataset_config(data, name="d", where="d.yaml").task == "detect"
    with pytest.raises(ConfigError) as info:
        parse_dataset_config({**data, "task": "segmnt"}, name="d", where="d.yaml")
    assert "segment" in info.value.hint
