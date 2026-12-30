"""盲文图像预处理与质量校验：灰度化、去噪、倾斜校正、二值化与凸点增强。

所有处理参数都集中在 :class:`PreprocessParams` 中，由命令行显式传入并随运行目录保存。
质量评估只依据可计算的图像指标（清晰度、对比度、亮度、尺寸、倾斜角），
给出可复核的问题列表，不把“看起来像不像盲文”包装成无法解释的分数。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from odplatform.braille.errors import BrailleInputError
from odplatform.common.fileio import atomic_write_bytes


@dataclass(frozen=True)
class PreprocessParams:
    """预处理与质量校验参数。"""

    max_side: int = 0
    """长边上限；0 表示保持原始分辨率。"""
    denoise_kernel: int = 3
    """高斯去噪核大小；1 表示不去噪，必须为正奇数。"""
    max_skew_deg: float = 8.0
    """允许倾斜校正的最大角度；超过时只报告问题，不强行旋转。"""
    blur_threshold: float = 40.0
    """拉普拉斯方差低于此值判为模糊。"""
    min_contrast: float = 12.0
    """灰度标准差低于此值判为对比度低。"""
    min_side: int = 320
    """短边小于此值判为分辨率过低。"""
    polarity: str = "auto"
    """凸点极性：dark（暗点）、light（亮点）或 auto。"""
    clahe_clip: float = 2.0
    """CLAHE 对比度限制。"""
    clahe_grid: int = 8
    """CLAHE 网格大小。"""
    dot_kernel: int = 15
    """凸点增强形态学核大小，必须为正奇数。"""
    min_dot_area: int = 4
    """二值图中保留的连通域最小像素数。"""

    def to_dict(self) -> dict[str, Any]:
        """转成可写入 JSON 的字典。"""
        return asdict(self)


@dataclass
class QualityReport:
    """单张图片的质量评估结果。"""

    width: int
    height: int
    blur_score: float
    mean_brightness: float
    contrast: float
    skew_angle_deg: float
    polarity: str
    issues: list[str]
    ok: bool

    def to_dict(self) -> dict[str, Any]:
        """转成可写入 JSON 的字典。"""
        return asdict(self)


def read_image(path: Path) -> np.ndarray:
    """读取 BGR 图片，兼容中文路径；读不到时抛出 BrailleInputError。"""
    target = Path(path)
    if not target.is_file():
        raise BrailleInputError(
            f"找不到图片文件：{target}",
            hint="请检查图片路径是否正确",
        )
    try:
        data = np.fromfile(target, dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception as exc:
        raise BrailleInputError(
            f"无法读取图片 {target}：{exc}",
            hint="请确认图片没有损坏，且格式为 JPG/PNG/BMP 等常见格式",
        ) from exc
    if image is None or image.size == 0:
        raise BrailleInputError(
            f"无法解码图片：{target}",
            hint="请确认图片文件没有损坏、扩展名与实际格式一致",
        )
    return image


def write_image(path: Path, image: np.ndarray) -> None:
    """把图片原子写入目标路径（通过扩展名选择编码格式），兼容中文路径。"""
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".bmp"}:
        raise BrailleInputError(
            f"不支持的输出图片格式：{suffix or '无扩展名'}",
            hint="输出图片只支持 .png / .jpg / .jpeg / .bmp",
        )
    ok, buffer = cv2.imencode(suffix, image)
    if not ok:
        raise BrailleInputError(
            f"图片编码失败：{target}",
            hint="请检查输出目录是否可写、图片数据是否正常",
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(target, buffer.tobytes())


def _rotate(image: np.ndarray, angle: float) -> np.ndarray:
    """绕图像中心旋转，边缘用复制填充以保持尺寸不变。"""
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle, 1.0)
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def estimate_skew(
    gray: np.ndarray,
    *,
    max_angle: float = 8.0,
    step: float = 0.5,
    polarity: str = "dark",
) -> float:
    """用投影轮廓方差估计使盲文行趋于水平的旋转角（度）。

    先把图像缩小并裁掉四周边缘（避免纸边、阴影干扰），按 ``polarity`` 用 Otsu
    提取凸点前景，然后在 ``[-max_angle, max_angle]`` 内搜索：旋转后按行求和，
    行投影方差最大时认为文本行最水平。返回的是需要施加的旋转角，正值表示逆时针
    旋转（与 ``cv2.getRotationMatrix2D`` 的角度方向一致）。
    """
    if gray.ndim != 2:
        raise ValueError("estimate_skew 需要灰度图")
    if max_angle <= 0:
        return 0.0
    if polarity not in {"dark", "light"}:
        raise ValueError("estimate_skew 的 polarity 只能是 dark 或 light")
    height, width = gray.shape[:2]
    scale = min(1.0, 480.0 / max(height, width))
    small = cv2.resize(
        gray,
        (max(1, round(width * scale)), max(1, round(height * scale))),
        interpolation=cv2.INTER_AREA,
    )
    # 纸边、装订线和光照渐变会让整页投影偏向最大搜索角；只使用中央区域估计。
    small_height, small_width = small.shape[:2]
    top = int(small_height * 0.08)
    bottom = max(top + 1, int(small_height * 0.92))
    left = int(small_width * 0.08)
    right = max(left + 1, int(small_width * 0.92))
    center = small[top:bottom, left:right]
    flag = cv2.THRESH_BINARY_INV if polarity == "dark" else cv2.THRESH_BINARY
    _, binary = cv2.threshold(center, 0, 255, flag + cv2.THRESH_OTSU)
    if cv2.countNonZero(binary) < 10:
        return 0.0
    coarse = np.arange(-max_angle, max_angle + step / 2.0, step * 2.0)
    fine = np.arange(-max_angle, max_angle + step / 2.0, step)

    def score(angle: float) -> float:
        rotated = _rotate(binary, float(angle))
        rows = rotated.sum(axis=1, dtype=np.float64)
        return float(np.var(rows))

    coarse_scores = [(float(angle), score(float(angle))) for angle in coarse]
    best_coarse = max(coarse_scores, key=lambda item: item[1])[0]
    nearby = [angle for angle in fine if abs(float(angle) - best_coarse) <= step * 2.0 + 1e-9]
    best = max(nearby, key=score) if nearby else best_coarse
    best_value = score(float(best))
    zero_value = score(0.0)
    # 旋转没有带来实质改善时不要引入无意义的微小角度。
    if best_value <= zero_value * 1.02:
        return 0.0
    return round(float(best), 2)


def _choose_polarity(gray: np.ndarray, polarity: str) -> str:
    """确定凸点极性；auto 时根据 Otsu 背景占比判断暗点还是亮点。"""
    if polarity not in {"auto", "dark", "light"}:
        raise BrailleInputError(
            f"polarity 只能是 auto、dark 或 light，当前为 {polarity!r}",
            hint="请在命令行使用 --polarity auto|dark|light",
        )
    if polarity != "auto":
        return polarity
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bright_fraction = float(cv2.countNonZero(binary)) / float(binary.size)
    return "dark" if bright_fraction >= 0.5 else "light"


def assess_quality(
    gray: np.ndarray,
    *,
    skew_angle_deg: float,
    polarity: str,
    params: PreprocessParams,
) -> QualityReport:
    """根据灰度图计算清晰度、亮度、对比度等质量指标并列出问题。"""
    height, width = gray.shape[:2]
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    mean_brightness = float(gray.mean())
    contrast = float(gray.std())
    issues: list[str] = []
    if min(width, height) < params.min_side:
        issues.append(f"分辨率偏低：短边 {min(width, height)}px < {params.min_side}px")
    if blur_score < params.blur_threshold:
        issues.append(f"图像偏模糊：清晰度 {blur_score:.1f} < {params.blur_threshold:.1f}")
    if contrast < params.min_contrast:
        issues.append(f"对比度偏低：{contrast:.1f} < {params.min_contrast:.1f}")
    if mean_brightness < 25.0:
        issues.append(f"图像过暗：平均亮度 {mean_brightness:.1f}")
    if mean_brightness > 235.0:
        issues.append(f"图像过亮：平均亮度 {mean_brightness:.1f}")
    if abs(skew_angle_deg) > params.max_skew_deg:
        issues.append(
            f"倾斜角过大：{skew_angle_deg:.2f}° 超过允许的 {params.max_skew_deg:.2f}°，未自动校正"
        )
    return QualityReport(
        width=int(width),
        height=int(height),
        blur_score=round(blur_score, 3),
        mean_brightness=round(mean_brightness, 3),
        contrast=round(contrast, 3),
        skew_angle_deg=float(skew_angle_deg),
        polarity=polarity,
        issues=issues,
        ok=not issues,
    )


_FRAMING_BLUR_SIGMA = 6.0
"""估计纸面背景时高斯模糊的尺度（像素）。"""
_FRAMING_STRONG_DIFF = 10.0
"""灰度与局部背景之差超过该值才视为“强细节”，对纸纹和轻微噪点不敏感。"""
_FRAMING_EMPTY_RATIO = 0.005
"""强细节像素占比低于该值视为画面几乎空白；实测正常盲文照片约 0.03–0.18。"""
_FRAMING_CROPPED_EDGE_RATIO = 0.35
"""四条边带内强细节密度都高于该值，才怀疑内容被裁切到页面内部。"""
_FRAMING_CROPPED_OVERALL_RATIO = 0.20
"""整体强细节占比同时高于该值，才怀疑是“裁到内容内部”；两条阈值同时满足才报。"""


def assess_framing(gray: np.ndarray) -> list[str]:
    """保守地识别“几乎空白”和“严重缺边”两类取景问题，返回问题说明。

    只做高置信度判断：空白判据要求强局部细节占比极低；缺边判据要求强细节
    同时紧贴四条边且整体密度很高。带深色桌面背景的实拍照片虽然边缘细节多，
    但整体强细节占比低，不会被误判。通过时返回空列表。
    """
    if gray is None or gray.size == 0:
        return []
    image = gray if gray.ndim == 2 else cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    height, width = image.shape[:2]
    if min(height, width) < 8:
        return []
    background = cv2.GaussianBlur(image, (0, 0), _FRAMING_BLUR_SIGMA)
    deviation = np.abs(image.astype(np.float32) - background.astype(np.float32))
    strong = deviation > _FRAMING_STRONG_DIFF
    overall = float(strong.mean())
    issues: list[str] = []
    if overall < _FRAMING_EMPTY_RATIO:
        issues.append(f"画面几乎空白：未检测到足够的盲文点迹或印刷纹理（细节占比 {overall:.2%}）")
        return issues
    band = max(3, round(min(height, width) * 0.01))
    edges = (
        float(strong[:band, :].mean()),
        float(strong[-band:, :].mean()),
        float(strong[:, :band].mean()),
        float(strong[:, -band:].mean()),
    )
    if min(edges) >= _FRAMING_CROPPED_EDGE_RATIO and overall >= _FRAMING_CROPPED_OVERALL_RATIO:
        issues.append(
            "画面疑似严重缺边：盲文或印刷内容紧贴并截断在四条边界，"
            "请拍全整页并保留四周空白后重新上传"
        )
    return issues


def enhance(
    gray: np.ndarray, *, polarity: str, params: PreprocessParams
) -> tuple[np.ndarray, np.ndarray, int]:
    """对灰度图做去噪、对比度增强、凸点增强和二值化。

    Returns:
        ``(enhanced_gray, binary_mask, blob_count)``；二值图中凸点为 255、背景为 0。
    """
    if params.denoise_kernel > 1:
        denoised = cv2.GaussianBlur(gray, (params.denoise_kernel, params.denoise_kernel), 0)
    else:
        denoised = gray
    grid = max(1, int(params.clahe_grid))
    clahe = cv2.createCLAHE(clipLimit=float(params.clahe_clip), tileGridSize=(grid, grid))
    contrasted = clahe.apply(denoised)

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (params.dot_kernel, params.dot_kernel))
    if polarity == "dark":
        dot_map = cv2.morphologyEx(contrasted, cv2.MORPH_BLACKHAT, kernel)
    else:
        dot_map = cv2.morphologyEx(contrasted, cv2.MORPH_TOPHAT, kernel)
    weights = (1.0, 0.8, 0.0)
    enhanced = cv2.addWeighted(contrasted, weights[0], dot_map, weights[1], weights[2])

    flag = cv2.THRESH_BINARY_INV if polarity == "dark" else cv2.THRESH_BINARY
    _, raw_mask = cv2.threshold(enhanced, 0, 255, flag + cv2.THRESH_OTSU)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(raw_mask, connectivity=8)
    cleaned = np.zeros_like(raw_mask)
    blobs = 0
    for label in range(1, count):
        if int(stats[label, cv2.CC_STAT_AREA]) >= max(1, params.min_dot_area):
            cleaned[labels == label] = 255
            blobs += 1
    return enhanced, cleaned, blobs


@dataclass
class ImagePreprocessResult:
    """单张图片的预处理产物与质量报告。"""

    width: int
    height: int
    output_width: int
    output_height: int
    quality: QualityReport
    applied_skew_deg: float
    blob_count: int
    grayscale: np.ndarray
    enhanced: np.ndarray
    binary: np.ndarray

    def to_dict(self) -> dict[str, Any]:
        """转成元数据字典（不含图像数组）。"""
        return {
            "width": self.width,
            "height": self.height,
            "output_width": self.output_width,
            "output_height": self.output_height,
            "quality": self.quality.to_dict(),
            "applied_skew_deg": self.applied_skew_deg,
            "blob_count": self.blob_count,
        }


def preprocess_image(
    image: np.ndarray, *, params: PreprocessParams | None = None
) -> ImagePreprocessResult:
    """对一张 BGR 图片执行质量评估与预处理，返回中间产物。

    处理顺序：可选缩放 → 灰度 → 估计倾斜并校正 → 质量评估 → 去噪、CLAHE、
    凸点增强、二值化与连通域清理。
    """
    if image is None or image.size == 0:
        raise BrailleInputError("输入图片为空", hint="请提供有效的 JPG/PNG/BMP 图片")
    if params is None:
        params = PreprocessParams()
    if params.denoise_kernel < 1 or params.denoise_kernel % 2 == 0:
        raise BrailleInputError(
            f"denoise_kernel 必须是正奇数，当前为 {params.denoise_kernel}",
            hint="例如 1（关闭）、3 或 5",
        )
    if params.dot_kernel < 3 or params.dot_kernel % 2 == 0:
        raise BrailleInputError(
            f"dot_kernel 必须是大于等于 3 的奇数，当前为 {params.dot_kernel}",
            hint="例如 9、15 或 21",
        )
    if params.max_side < 0:
        raise BrailleInputError(
            f"max_side 不能为负数，当前为 {params.max_side}",
            hint="0 表示保持原始分辨率",
        )
    working = image
    if params.max_side > 0 and max(image.shape[:2]) > params.max_side:
        height, width = image.shape[:2]
        ratio = params.max_side / float(max(height, width))
        resized = cv2.resize(
            image,
            (max(1, round(width * ratio)), max(1, round(height * ratio))),
            interpolation=cv2.INTER_AREA,
        )
        working = resized
    gray = cv2.cvtColor(working, cv2.COLOR_BGR2GRAY) if working.ndim == 3 else working.copy()
    polarity = _choose_polarity(gray, params.polarity)
    angle = estimate_skew(gray, max_angle=params.max_skew_deg, polarity=polarity)
    quality = assess_quality(gray, skew_angle_deg=angle, polarity=polarity, params=params)
    applied = 0.0
    if abs(angle) <= params.max_skew_deg and abs(angle) >= 0.05:
        deskewed = _rotate(gray, angle)
        applied = angle
    else:
        deskewed = gray
    enhanced, binary, blobs = enhance(deskewed, polarity=polarity, params=params)
    height, width = gray.shape[:2]
    return ImagePreprocessResult(
        width=int(width),
        height=int(height),
        output_width=int(deskewed.shape[1]),
        output_height=int(deskewed.shape[0]),
        quality=quality,
        applied_skew_deg=applied,
        blob_count=blobs,
        grayscale=deskewed,
        enhanced=enhanced,
        binary=binary,
    )
