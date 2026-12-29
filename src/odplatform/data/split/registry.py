"""划分方法与预置方案的注册表。

通用的注册表实现在基础层（common/registry.py）；这两张具体的表属于数据划分，所以定义在这里。
划分方法写在 methods/ 包里、预置方案写在 presets/ 包里；导入本模块时自动导入它们。
"""

from odplatform.common.registry import Registry, import_all

SPLITTERS = Registry("划分方法")  # 名字 → 划分函数
PRESETS = Registry("划分预置方案")  # 名字 → 按官方清单等规则生成划分的函数

import_all("odplatform.data.split.presets")  # 放在最后：表已经建好，各模块才能登记进来
import_all("odplatform.data.split.methods")
