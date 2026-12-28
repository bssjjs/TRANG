"""架构约束：模块之间谁能依赖谁（ADR 0006）。

依赖方向只能是：命令行（odplatform.cli）→ 功能模块（D1 起出现）→ 基础层（odplatform.common）。
反方向的依赖会让基础层没法单独复用、没法单独测试，所以写成测试自动检查。
这类“检查架构规则的测试”叫架构适应度函数（architecture fitness function）。
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def odp_imports(path: Path) -> set[str]:
    """找出一个源文件里导入的所有 odplatform 模块名（只看绝对导入：相对导入已由 ruff 禁止）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):  # 遍历语法树里的每一个节点
        if isinstance(node, ast.Import):  # import odplatform.xxx
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)  # from odplatform.xxx import yyy
    return {name for name in found if name == "odplatform" or name.startswith("odplatform.")}


def module_name(path: Path) -> str:
    """src/odplatform/common/paths.py -> odplatform.common.paths"""
    return ".".join(path.relative_to(SRC).with_suffix("").parts)


def all_modules() -> dict[str, set[str]]:
    """{模块名: 它导入的 odplatform 模块集合}"""
    return {module_name(p): odp_imports(p) for p in (SRC / "odplatform").rglob("*.py")}


def test_common_depends_only_on_itself():
    """基础层只能依赖根包 odplatform（读版本号）和基础层自己。"""
    for module, imports in all_modules().items():
        if not module.startswith("odplatform.common"):
            continue
        bad = {i for i in imports if i != "odplatform" and not i.startswith("odplatform.common")}
        assert not bad, f"{module} 不应依赖 {sorted(bad)}：基础层不许依赖命令行和功能模块"


def test_only_cli_depends_on_cli():
    """命令行是最外层：只有命令行自己（和 __main__）可以导入它。"""
    for module, imports in all_modules().items():
        if module.startswith("odplatform.cli") or module == "odplatform.__main__":
            continue
        bad = {i for i in imports if i.startswith("odplatform.cli")}
        assert not bad, f"{module} 不应依赖命令行 {sorted(bad)}"


def is_feature(module: str) -> bool:
    """是不是功能模块：odplatform 下除命令行、基础层、根包和入口之外的子包，例如 odplatform.reset。"""
    parts = module.split(".")
    return len(parts) >= 2 and parts[1] not in {"cli", "common", "__init__", "__main__"}


def test_features_do_not_depend_on_cli():
    """功能模块在中间层：只能依赖基础层和功能模块，不能依赖命令行。"""
    features = {m: imports for m, imports in all_modules().items() if is_feature(m)}
    assert features, "没有找到任何功能模块：规则可能写错了，这条测试在空转"
    for module, imports in features.items():
        bad = {i for i in imports if i.startswith("odplatform.cli")}
        assert not bad, f"功能模块 {module} 不应依赖命令行 {sorted(bad)}：只有命令行调用功能模块"


def data_part(module: str) -> str | None:
    """模块属于数据模块的哪一部分："core"、某个功能子包的名字（如 "convert"），不在数据模块里时为 None。"""
    parts = module.split(".")
    return parts[2] if len(parts) >= 3 and parts[1] == "data" else None


def test_data_core_depends_on_no_subpackage():
    """data.core 是数据模块的核心：只依赖基础层和自己，不依赖任何功能子包。"""
    for module, imports in all_modules().items():
        if data_part(module) != "core":
            continue
        bad = {i for i in imports if data_part(i) not in (None, "core")}
        assert not bad, f"{module} 不应依赖 {sorted(bad)}：core 不能依赖功能子包"


def test_data_subpackages_depend_only_on_core():
    """数据模块的功能子包只依赖 data.core，彼此不互相依赖。"""
    subpackages = set()
    for module, imports in all_modules().items():
        part = data_part(module)
        if part in (None, "core", "__init__"):
            continue
        subpackages.add(part)
        bad = {i for i in imports if data_part(i) not in (None, "core", part)}
        assert not bad, f"{module} 不应依赖 {sorted(bad)}：功能子包只依赖 data.core"
    assert subpackages, "没有找到任何数据功能子包：规则可能写错了，这条测试在空转"
