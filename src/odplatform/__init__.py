"""
BRAP：基于YOLO的盲文凸点定位与常用字符识别系统（内部包名沿用 odplatform）。

版本号只在 pyproject.toml 中写一次（ADR 0002）。这里从“安装信息”里读取，
两处永远一致：改版本只改 pyproject.toml，不用记得同步改代码。
"""

from importlib.metadata import version

__version__ = version("odplatform")
