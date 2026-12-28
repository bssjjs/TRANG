"""注册表第一版：按名字登记与查找，重名报错，查不到时提示最相近的名字。"""

import pytest

from odplatform.common.errors import InvalidNameError, NotRegisteredError
from odplatform.common.registry import Registry, import_all


def make_demo():
    """一张演示用的表，登记 voc 和 coco 两项。"""
    demo = Registry("读取器")

    @demo.register("voc", description="Pascal VOC")
    def demo_voc():
        return "voc"

    @demo.register("coco", description="COCO JSON")
    def demo_coco():
        return "coco"

    return demo


def test_register_and_get():
    """登记之后按名字取出，装饰器原样返回函数。"""
    demo = make_demo()
    assert demo.get("voc")() == "voc"
    assert demo.names() == ["coco", "voc"]
    assert "coco" in demo and len(demo) == 2


def test_entry_keeps_description_and_origin():
    """每一项记下说明和定义位置。"""
    entry = make_demo().entry("voc")
    assert entry.description == "Pascal VOC"
    assert "demo_voc" in entry.origin and "第" in entry.origin


def test_unknown_name_suggests_closest():
    """查不到时提示最相近的名字，并列出全部可选项。"""
    with pytest.raises(NotRegisteredError) as info:
        make_demo().get("cocoo")
    assert "cocoo" in info.value.message
    assert "是不是想写 coco" in info.value.hint
    assert "coco、voc" in info.value.hint


def test_unknown_name_without_close_match_lists_choices():
    """完全猜不到时，只列出可选项。"""
    with pytest.raises(NotRegisteredError) as info:
        make_demo().get("labelme")
    assert "是不是" not in info.value.hint
    assert "coco、voc" in info.value.hint


def test_duplicate_name_reports_both_places():
    """两处代码登记同一个名字：报错，并指出两处定义的位置。"""
    demo = make_demo()
    with pytest.raises(ValueError) as info:

        @demo.register("voc", description="另一个 VOC")
        def another_voc():
            return "other"

    assert "demo_voc" in str(info.value) and "another_voc" in str(info.value)


def test_same_function_registered_again_is_not_duplicate():
    """同一处代码重复执行（比如模块被重新导入）不算重名。"""
    demo = Registry("读取器")

    def read_x():
        return "x"

    demo.register("x", description="演示")(read_x)
    demo.register("x", description="演示")(read_x)
    assert demo.names() == ["x"]


def test_name_and_description_are_checked():
    """名字要符合命名规则，说明不能为空。"""
    demo = Registry("读取器")
    with pytest.raises(InvalidNameError):
        demo.register("VOC", description="大写不行")
    with pytest.raises(ValueError):
        demo.register("voc", description="  ")


def test_import_all_imports_every_module(tmp_path, monkeypatch):
    """import_all 导入包下面的每个模块：新增一个文件就会被导入，不用改任何清单。"""
    pkg = tmp_path / "demo_plugins"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "alpha.py").write_text("LOADED = True\n", encoding="utf-8")
    (pkg / "beta.py").write_text("LOADED = True\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert import_all("demo_plugins") == ["demo_plugins.alpha", "demo_plugins.beta"]
