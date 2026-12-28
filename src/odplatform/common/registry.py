"""注册表：名字 → 实现（ADR 0014）。

可扩展的地方（比如数据的各种格式）不写 if/elif 分派，而是让每个实现用装饰器把自己登记进一张表，
流程代码只按名字查表。加一种实现只新增一个文件，不改动已有的代码。

    SHAPES = Registry("形状")

    @SHAPES.register("circle", description="圆形")
    def draw_circle(size): ...

    draw = SHAPES.get("circle")   # 写错名字时，错误提示会给出最相近的名字

这是第一版：名字检查、重名报错、查不到时提示。它不含任何业务知识，所以放在基础层。
"""

from __future__ import annotations

import difflib
import importlib
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from odplatform.common.errors import NotRegisteredError
from odplatform.common.naming import check_name

F = TypeVar("F", bound=Callable[..., Any])


@dataclass(frozen=True)
class Entry:
    """注册表里的一项。

    Attributes:
        name: 登记的名字，例如 "voc"。
        obj: 登记的实现（函数）。
        description: 一句话说明，列出可选项时显示。
        origin: 定义位置，例如 "shapes.draw_circle（第 23 行）"。
    """

    name: str
    obj: Callable[..., Any]
    description: str
    origin: str


class Registry:
    """一张“名字 → 实现”的表。

    Args:
        kind: 这张表登记的是什么，用在错误信息里，例如 "读取器"。
    """

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._entries: dict[str, Entry] = {}

    def register(self, name: str, *, description: str) -> Callable[[F], F]:
        """装饰器：把被装饰的函数登记为 name。函数本身原样返回，照常可以直接调用。

        Args:
            name: 名字，必须符合命名规则（小写字母、数字、- 和 _）。
            description: 一句话说明，不能为空。

        Raises:
            InvalidNameError: 名字不合法。
            ValueError: 说明为空；或者这个名字已经被另一处代码登记过（错误信息里给出两处位置）。
        """
        check_name(name, f"{self.kind}名")
        if not description.strip():
            raise ValueError(f"{self.kind}“{name}”缺少说明：register 必须写 description")

        def decorator(obj: F) -> F:
            origin = _origin(obj)
            old = self._entries.get(name)
            # 同一处代码重复执行（比如重新导入）不算重名
            if old is not None and old.origin != origin:
                raise ValueError(
                    f"{self.kind}“{name}”被登记了两次：\n  第一处：{old.origin}\n  第二处：{origin}"
                )
            self._entries[name] = Entry(name, obj, description.strip(), origin)
            return obj

        return decorator

    def get(self, name: str) -> Callable[..., Any]:
        """按名字取出实现。

        Raises:
            NotRegisteredError: 没有这个名字。提示里列出全部可选项，能猜到时给出最相近的名字。
        """
        return self.entry(name).obj

    def entry(self, name: str) -> Entry:
        """按名字取出完整的一项（实现、说明、定义位置）。

        Raises:
            NotRegisteredError: 没有这个名字。
        """
        if name in self._entries:
            return self._entries[name]
        names = self.names()
        # 拼错一两个字母也能猜到
        close = difflib.get_close_matches(str(name), names, n=1, cutoff=0.6)
        choices = "、".join(names) if names else "（还没有任何登记）"
        guess = f"是不是想写 {close[0]}？" if close else ""
        raise NotRegisteredError(
            f"没有名为“{name}”的{self.kind}", hint=f"{guess}可选的有：{choices}"
        )

    def names(self) -> list[str]:
        """全部名字，按字母排序。"""
        return sorted(self._entries)

    def entries(self) -> list[Entry]:
        """全部登记项，按名字排序。"""
        return [self._entries[n] for n in self.names()]

    def __contains__(self, name: object) -> bool:
        return name in self._entries

    def __len__(self) -> int:
        return len(self._entries)


def _origin(obj: Callable[..., Any]) -> str:
    """函数的定义位置：模块、名字和行号。重名时据此判断是不是同一处代码。"""
    code = getattr(obj, "__code__", None)
    line = f"（第 {code.co_firstlineno} 行）" if code else ""
    return f"{obj.__module__}.{getattr(obj, '__qualname__', repr(obj))}{line}"


def import_all(package: str) -> list[str]:
    """导入一个包下面的全部模块，让它们用装饰器把自己登记进表，返回导入的模块名。

    这样加一种实现只要在包里新增一个文件，不需要回来改任何“导入清单”。

    Args:
        package: 包名，例如 "odplatform.data.convert.readers"。
    """
    pkg = importlib.import_module(package)
    names = sorted(f"{package}.{info.name}" for info in pkgutil.iter_modules(pkg.__path__))
    for name in names:
        importlib.import_module(name)
    return names
