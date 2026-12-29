"""盲文类别规范：六点位模式与 63 个盲符类别的对应关系。

DSBI 与 Angelina 两个数据集都用 1–63 的整数表示六点位盲符，位权从点 1 到点 6 依次是
1、2、4、8、16、32；点 1、2、3 是左列从上到下，点 4、5、6 是右列从上到下。
统一用 ``b01``–``b63`` 作为类别名，两个数据集读进来后类别可以直接合并使用。
"""

from __future__ import annotations

from collections.abc import Sequence

DOT_WEIGHTS: tuple[int, ...] = (1, 2, 4, 8, 16, 32)
"""六个点位的位权，顺序为点 1 到点 6。"""

BRAILLE_CLASSES: tuple[str, ...] = tuple(f"b{mask:02d}" for mask in range(1, 64))
"""全部 63 个非空盲符类别，类别编号 0–62 依次对应点位模式 1–63。"""


def mask_from_dots(bits: Sequence[int]) -> int:
    """把六个点位的 0/1 标记换算成 1–63 的点位模式。

    Args:
        bits: 长度 6 的 0/1 序列，顺序为点 1 到点 6；1 表示该点凸起。

    Returns:
        点位模式，范围 0–63；六个点都没有时为 0。

    Raises:
        ValueError: 长度不是 6，或者某一位不是 0/1。
    """
    if len(bits) != 6:
        raise ValueError(f"盲符应有 6 个点位，实际有 {len(bits)} 个")
    mask = 0
    for index, bit in enumerate(bits):
        if bit not in (0, 1):
            raise ValueError(f"第 {index + 1} 个点位只能是 0 或 1，实际是 {bit!r}")
        mask |= int(bit) << index
    return mask


def dots_of(mask: int) -> tuple[bool, ...]:
    """把一个点位模式还原成六个点位的 0/1 标记。

    Args:
        mask: 点位模式，范围 0–63。

    Returns:
        长度为 6 的布尔元组，顺序为点 1 到点 6。

    Raises:
        ValueError: 点位模式不在 0–63 之内。
    """
    _check_mask(mask)
    return tuple(bool(mask & weight) for weight in DOT_WEIGHTS)


def class_name(mask: int) -> str:
    """把 1–63 的点位模式换成类别名 ``b01``–``b63``。

    Args:
        mask: 点位模式，范围 1–63。

    Returns:
        类别名，例如 27 对应 ``b27``。

    Raises:
        ValueError: 点位模式是 0（空盲符）或超出 63。
    """
    if not 1 <= mask <= 63:
        raise ValueError(f"盲符类别只接受 1–63 的点位模式，实际是 {mask}")
    return f"b{mask:02d}"


def class_mask(name: str) -> int:
    """把类别名 ``b01``–``b63`` 换回 1–63 的点位模式。

    Args:
        name: 类别名。

    Returns:
        对应的点位模式。

    Raises:
        ValueError: 不是 ``b`` 加两位数字，或者表示的点位模式不在 1–63 之内。
    """
    if not (len(name) == 3 and name[0] == "b" and name[1:].isascii() and name[1:].isdigit()):
        raise ValueError(f"盲符类别名应写成 b01–b63，实际是 {name!r}")
    mask = int(name[1:])
    if not 1 <= mask <= 63:
        raise ValueError(f"盲符类别名应写成 b01–b63，实际是 {name!r}")
    return mask


def _check_mask(mask: int) -> None:
    """检查点位模式是否在 0–63 之内。"""
    if not 0 <= mask <= 63:
        raise ValueError(f"点位模式应在 0–63 之内，实际是 {mask}")
