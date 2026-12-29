"""训练配置：YAML 解析、校验与目录规则。

训练配置放在工作区的 ``configs/train/<name>.yaml``，文件名就是配置名。
所有会影响训练结果与资源占用的参数都写在配置里，实际生效的值会写进运行目录的
``config.yaml``，保证一次训练可以按原配置复现。

盲文是方向敏感的目标：左右翻转会交换左列（1/2/3 点）与右列（4/5/6 点），
上下翻转会交换上下点位，复制粘贴的默认模式还可能镜像粘贴的盲符。因此这里直接拒绝
非零的 ``fliplr``、``flipud``、``copy_paste`` 与非空的 ``auto_augment``，避免实验里
悄悄产生错误的点位类别。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from odplatform.common.errors import ConfigError
from odplatform.common.fileio import read_yaml
from odplatform.common.naming import check_name
from odplatform.common.paths import area_dir

# 训练配置的顶层键；未列出的键一律报错，避免拼写错误被悄悄忽略
TOP_KEYS = frozenset(
    {
        "name",
        "dataset",
        "extra_train",
        "model",
        "imgsz",
        "batch",
        "epochs",
        "patience",
        "workers",
        "cache",
        "seed",
        "device",
        "max_det",
        "optimizer",
        "nbs",
        "lr0",
        "verbose",
        "mlflow",
        "augment",
    }
)

# 所有会写进训练配置的增强项。默认值按盲文场景选择：不做翻转、不做自动增强，
# 保留有限的平移、缩放、亮度/对比度扰动与马赛克（只用原图及其变换后的像素，不改类别）。
AUGMENT_DEFAULTS: dict[str, Any] = {
    "fliplr": 0.0,
    "flipud": 0.0,
    "auto_augment": None,
    "mosaic": 1.0,
    "close_mosaic": 10,
    "scale": 0.5,
    "translate": 0.1,
    "degrees": 0.0,
    "shear": 0.0,
    "perspective": 0.0,
    "hsv_h": 0.015,
    "hsv_s": 0.7,
    "hsv_v": 0.4,
    "erasing": 0.4,
    "mixup": 0.0,
    "copy_paste": 0.0,
}


@dataclass(frozen=True)
class TrainConfig:
    """一次训练实验的完整配置。

    Attributes:
        name: 配置名，必须与配置文件（不含扩展名）一致，也用于运行产物里的识别。
        dataset: 已划分的数据集名，例如 ``dsbi``。
        extra_train: 额外参与训练的数据集名列表（只把它们的 train 划分追加到训练集），
            例如 ``["angelina"]``；验证集与测试集始终只使用主数据集自己的划分。
            每个额外数据集必须与主数据集使用完全相同的类别表。
        model: 初始权重路径；相对路径按工作区根目录解析，例如
            ``data/raw/pretrained/yolo11n.pt``。
        imgsz: 输入图像边长（正方形），必须是 32 的倍数；640 是常用基线，960/1024
            用于尝试小目标。实际推理仍需按业务要求另行评估。
        batch: 每批图像数。
        epochs: 最大训练轮数。
        patience: 早停等待轮数；验证集指标连续这么多轮没有提升就停止。
        workers: 数据加载进程数；Windows 下必须由带 main 守卫的入口启动训练。
        cache: 数据缓存方式：``"disk"``、``"ram"`` 或 ``False``。
        seed: 随机种子；同时启用确定性训练。
        device: 训练设备，例如 ``"0"`` 或 ``"cpu"``。
        max_det: 验证时每张图最多保留的检测框数；DSBI 单图可达 557 个盲符，不能低于此值。
        optimizer: Ultralytics 优化器名，``"auto"`` 表示由框架自动选择。
        nbs: Ultralytics 的名义批大小，用于梯度累积与自动学习率估算。默认 64
            在仅 40 张训练图时会让每个 epoch 只有 1 次参数更新；小数据集应显式
            调小（例如与 batch 相同），否则训练步数会被严重压缩。
        lr0: 初始学习率；``None`` 表示沿用 Ultralytics 的默认值或自动选择。
        verbose: 是否让 Ultralytics 打印逐轮日志；训练详情始终写入运行日志。
        mlflow: 是否把本次训练记录到 MLflow（默认 True）；初始化或记录失败不会让
            训练失败，只在运行摘要里记 ``mlflow.status = "failed"``。
        augment: 合并默认值后的增强参数。
    """

    name: str
    dataset: str
    model: str
    imgsz: int
    batch: int
    epochs: int
    patience: int = 40
    workers: int = 4
    cache: str | bool = "disk"
    seed: int = 0
    device: str = "0"
    max_det: int = 1000
    optimizer: str = "auto"
    nbs: int = 64
    lr0: float | None = None
    verbose: bool = False
    mlflow: bool = True
    extra_train: tuple[str, ...] = ()
    augment: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """转成可写入 YAML/JSON 的普通字典。"""
        data = asdict(self)
        data["extra_train"] = list(self.extra_train)
        return data


def load_train_config(name: str) -> TrainConfig:
    """按名称读取并校验训练配置。

    Args:
        name: 训练配置名，对应 ``configs/train/<name>.yaml``。

    Returns:
        校验后的训练配置。

    Raises:
        InvalidNameError: 名称不符合小写字母、数字、-、_ 的规则。
        ConfigError: 配置文件不存在或内容不合法。
    """
    name = check_name(name, "训练配置名")
    folder = area_dir("configs") / "train"
    path = folder / f"{name}.yaml"
    if not path.is_file():
        available = sorted(p.stem for p in folder.glob("*.yaml")) if folder.is_dir() else []
        hint = (
            "可用的训练配置：" + "、".join(available) if available else f"请在 {path} 创建训练配置"
        )
        raise ConfigError(f"没有找到训练配置“{name}”", hint=hint)
    data = read_yaml(path)
    return parse_train_config(data, name=name, where=f"configs/train/{name}.yaml")


def parse_train_config(data: Any, *, name: str, where: str) -> TrainConfig:
    """解析并校验训练配置字典。

    Args:
        data: YAML 解析后的对象。
        name: 期望的配置名。
        where: 出现错误时用于说明位置，例如 ``configs/train/baseline.yaml``。

    Returns:
        训练配置。

    Raises:
        ConfigError: 配置不是对象、缺少必填项、类型或取值不合法。
    """
    if not isinstance(data, dict):
        _fail(where, "根节点", "必须是映射（键值对）", "请按 configs/train 下的示例 YAML 书写")

    _check_keys(data, TOP_KEYS, where, "训练配置")
    for required in ("name", "dataset", "model", "imgsz", "batch", "epochs"):
        if required not in data:
            _fail(where, required, "没有填写", "这是必填项，请补充到训练配置里")

    config_name = data["name"]
    if not isinstance(config_name, str) or not config_name:
        _fail(where, "name", "必须是非空字符串", "填写与配置文件名一致的名称")
    if config_name != name:
        _fail(
            where,
            "name",
            f"是“{config_name}”，与文件名“{name}”不一致",
            "把 name 改成与文件名相同，或重命名配置文件",
        )
    check_name(config_name, "训练配置名")

    dataset = data["dataset"]
    if not isinstance(dataset, str) or not dataset.strip():
        _fail(where, "dataset", "必须是非空字符串", "填写数据集名，例如 dsbi")
    dataset = check_name(dataset.strip(), "数据集名")
    extra_train = _extra_train(data, where, dataset)

    model = data["model"]
    if not isinstance(model, str) or not model.strip():
        _fail(
            where,
            "model",
            "必须是非空字符串",
            "填写权重文件路径，例如 data/raw/pretrained/yolo11n.pt",
        )
    model = model.strip()

    imgsz = _positive_int(data, "imgsz", where)
    if imgsz % 32 != 0:
        _fail(where, "imgsz", f"是 {imgsz}，必须是 32 的倍数", "常用取值：640、960、1024")
    batch = _positive_int(data, "batch", where)
    epochs = _positive_int(data, "epochs", where)
    patience = _positive_int(data, "patience", where, default=40, allow_zero=True)
    workers = _non_negative_int(data, "workers", where, default=4)
    seed = _non_negative_int(data, "seed", where, default=0)
    max_det = _positive_int(data, "max_det", where, default=1000)
    optimizer = _string_or_default(data, "optimizer", where, "auto")
    nbs = _positive_int(data, "nbs", where, default=64)
    lr0 = _optional_positive_float(data, "lr0", where)
    verbose = _bool_or_default(data, "verbose", where, False)
    mlflow = _bool_or_default(data, "mlflow", where, True)
    device = _device(data, where)
    cache = _cache(data, where)
    augment = _augment(data, where, epochs)

    return TrainConfig(
        name=config_name,
        dataset=dataset,
        extra_train=extra_train,
        model=model,
        imgsz=imgsz,
        batch=batch,
        epochs=epochs,
        patience=patience,
        workers=workers,
        cache=cache,
        seed=seed,
        device=device,
        max_det=max_det,
        optimizer=optimizer,
        nbs=nbs,
        lr0=lr0,
        verbose=verbose,
        mlflow=mlflow,
        augment=augment,
    )


def _fail(where: str, key: str, problem: str, fix: str) -> None:
    """抛出带位置、问题与修复提示的配置错误。"""
    raise ConfigError(f"{where} 的 {key} {problem}", hint=fix)


def _extra_train(data: dict[str, Any], where: str, dataset: str) -> tuple[str, ...]:
    """解析额外参与训练的数据集名（只取它们的 train 划分）。"""
    if "extra_train" not in data or data["extra_train"] is None:
        return ()
    raw = data["extra_train"]
    if not isinstance(raw, list):
        _fail(
            where,
            "extra_train",
            f"必须是数据集名列表，现在是 {raw!r}",
            '例如填写 extra_train: ["angelina"]；不启用时写 [] 或省略',
        )
    names: list[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, str) or not item.strip():
            _fail(
                where,
                f"extra_train[{index}]",
                f"必须是非空字符串，现在是 {item!r}",
                "填写已划分的数据集名，例如 angelina",
            )
        name = check_name(item.strip(), "数据集名")
        if name == dataset:
            _fail(
                where,
                "extra_train",
                f"不能包含主数据集“{dataset}”",
                "extra_train 只写额外追加的数据集；主数据集已经自动参与训练",
            )
        if name in names:
            _fail(
                where,
                "extra_train",
                f"里的数据集“{name}”重复出现",
                "每个额外数据集只写一次",
            )
        names.append(name)
    return tuple(names)


def _check_keys(data: dict[str, Any], allowed: frozenset[str], where: str, what: str) -> None:
    """检查配置里没有未知键，并尽量给出拼写建议。"""
    unknown = sorted(set(data) - allowed)
    if not unknown:
        return
    suggestions: list[str] = []
    for key in unknown:
        close = sorted(allowed, key=lambda candidate: _edit_distance(key, candidate))[:1]
        if close and _edit_distance(key, close[0]) <= 3:
            suggestions.append(f"{key}（是不是 {close[0]}？）")
        else:
            suggestions.append(key)
    hint = f"{what}可用的键：{', '.join(sorted(allowed))}"
    raise ConfigError(f"{where} 有未知配置项：{'、'.join(suggestions)}", hint=hint)


def _edit_distance(left: str, right: str) -> int:
    """计算两个字符串的编辑距离（只用于拼写建议）。"""
    previous = list(range(len(right) + 1))
    for i, lch in enumerate(left, 1):
        current = [i]
        for j, rch in enumerate(right, 1):
            current.append(
                min(
                    previous[j] + 1,
                    current[j - 1] + 1,
                    previous[j - 1] + (lch != rch),
                )
            )
        previous = current
    return previous[-1]


def _positive_int(
    data: dict[str, Any],
    key: str,
    where: str,
    *,
    default: int | None = None,
    allow_zero: bool = False,
) -> int:
    if key not in data:
        if default is None:
            _fail(where, key, "没有填写", "这是必填项，请填写正整数")
        return default
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(where, key, f"必须是整数，现在是 {value!r}", "填写整数，不要加引号或小数点")
    if value < 0 or (value == 0 and not allow_zero):
        fix = "填写大于 0 的整数" if not allow_zero else "填写大于或等于 0 的整数"
        _fail(where, key, f"是 {value}，不合法", fix)
    return value


def _non_negative_int(data: dict[str, Any], key: str, where: str, *, default: int) -> int:
    return _positive_int(data, key, where, default=default, allow_zero=True)


def _string_or_default(data: dict[str, Any], key: str, where: str, default: str) -> str:
    if key not in data:
        return default
    value = data[key]
    if not isinstance(value, str) or not value.strip():
        _fail(where, key, f"必须是非空字符串，现在是 {value!r}", f"填写非空字符串，例如 {default}")
    return value.strip()


def _bool_or_default(data: dict[str, Any], key: str, where: str, default: bool) -> bool:
    if key not in data:
        return default
    value = data[key]
    if not isinstance(value, bool):
        _fail(where, key, f"必须是 true 或 false，现在是 {value!r}", "填写 true 或 false")
    return value


def _optional_positive_float(data: dict[str, Any], key: str, where: str) -> float | None:
    """读取可选的正小数；未填写或显式 null 时返回 None。"""
    if key not in data or data[key] is None:
        return None
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(where, key, f"必须是数字或 null，现在是 {value!r}", "填写大于 0 且不超过 1 的小数")
    number = float(value)
    if not 0.0 < number <= 1.0:
        _fail(where, key, f"是 {number}，超出范围", "填写大于 0 且不超过 1 的小数，例如 0.001")
    return number


def _device(data: dict[str, Any], where: str) -> str:
    if "device" not in data:
        return "0"
    value = data["device"]
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        _fail(
            where,
            "device",
            f"必须是字符串或整数，现在是 {value!r}",
            '填写 "0"（第一块 GPU）或 "cpu"',
        )
    text = str(value).strip()
    if not text:
        _fail(where, "device", "不能为空", '填写 "0" 或 "cpu"')
    return text


def _cache(data: dict[str, Any], where: str) -> str | bool:
    if "cache" not in data:
        return "disk"
    value = data["cache"]
    if isinstance(value, bool):
        if value:
            _fail(
                where,
                "cache",
                "为 true，语义不明确",
                '填写 "disk"（缓存到磁盘）、"ram"（缓存到内存）或 false（不缓存）',
            )
        return False
    if isinstance(value, str) and value.strip().lower() in {"disk", "ram"}:
        return value.strip().lower()
    _fail(
        where,
        "cache",
        f"必须是 disk、ram 或 false，现在是 {value!r}",
        '填写 "disk"、"ram" 或 false',
    )


def _augment(data: dict[str, Any], where: str, epochs: int) -> dict[str, Any]:
    raw = data.get("augment", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        _fail(
            where, "augment", "必须是映射（键值对）", "按示例 YAML 写 augment: {fliplr: 0.0, ...}"
        )
    _check_keys(raw, frozenset(AUGMENT_DEFAULTS), where, "augment ")
    merged = dict(AUGMENT_DEFAULTS)
    for key, value in raw.items():
        merged[key] = _augment_value(key, value, where, epochs)
    # 默认值也必须做方向安全检查（万一以后有人改了默认值）
    for key in ("fliplr", "flipud", "copy_paste"):
        value = merged[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or float(value) != 0.0:
            _fail(
                where,
                f"augment.{key}",
                f"必须为 0.0，现在是 {value!r}",
                "盲文左右/上下翻转或镜像粘贴会改变点位编号与类别，禁止用于训练",
            )
    if merged["auto_augment"] is not None:
        _fail(
            where,
            "augment.auto_augment",
            "必须为 null",
            "自动增强可能翻转或旋转图像，破坏盲文点位方向；请保持 null",
        )
    return merged


def _augment_value(key: str, value: Any, where: str, epochs: int) -> Any:
    if key == "auto_augment":
        if value is None or (
            isinstance(value, str) and value.strip().lower() in {"none", "null", ""}
        ):
            return None
        _fail(
            where,
            "augment.auto_augment",
            f"必须为 null，现在是 {value!r}",
            "自动增强可能翻转或旋转图像，破坏盲文点位方向；请保持 null",
        )
    if key == "close_mosaic":
        if isinstance(value, bool) or not isinstance(value, int):
            _fail(
                where,
                "augment.close_mosaic",
                f"必须是整数，现在是 {value!r}",
                "填写 0 到 epochs 之间的整数",
            )
        if value < 0 or value > epochs:
            _fail(
                where,
                "augment.close_mosaic",
                f"是 {value}，超出范围",
                f"填写 0 到 epochs（当前 {epochs}）之间的整数",
            )
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(
            where, f"augment.{key}", f"必须是数字，现在是 {value!r}", "填写 0.0 到 1.0 之间的小数"
        )
    number = float(value)
    if number < 0:
        _fail(where, f"augment.{key}", f"是 {number}，不能为负数", "填写非负数")
    if key in {"fliplr", "flipud"} and number != 0.0:
        _fail(
            where,
            f"augment.{key}",
            f"必须为 0.0，现在是 {number}",
            "盲文左右/上下翻转会改变点位编号与类别（例如 b12 翻转后不再是 b12），禁止使用",
        )
    if key == "copy_paste" and number != 0.0:
        _fail(
            where,
            "augment.copy_paste",
            f"必须为 0.0，现在是 {number}",
            "复制粘贴默认会镜像粘贴的盲文盲符，改变点位类别；请保持 0.0",
        )
    if key in {"mosaic", "scale", "translate", "mixup"} and number > 1.0:
        _fail(where, f"augment.{key}", f"是 {number}，超出范围", "填写 0.0 到 1.0 之间的小数")
    if key in {"hsv_h", "hsv_s", "hsv_v"} and number > 1.0:
        _fail(where, f"augment.{key}", f"是 {number}，超出范围", "填写 0.0 到 1.0 之间的小数")
    return number
