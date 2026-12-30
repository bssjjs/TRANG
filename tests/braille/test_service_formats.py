"""预处理服务支持的图片格式：网页可上传的格式也必须能被真实链路处理。"""

from pathlib import Path

import numpy as np
from PIL import Image

from odplatform.braille.preprocess import PreprocessParams
from odplatform.braille.service import preprocess_path


def _dot_image(width: int = 360, height: int = 420) -> np.ndarray:
    image = np.full((height, width, 3), 200, dtype=np.uint8)
    for row in range(60, height - 60, 40):
        for col in range(60, width - 60, 30):
            image[row : row + 6, col : col + 6] = 0
    return image


def test_preprocess_path_accepts_webp_and_tiff(tmp_path: Path, workspace: Path):
    """WebP、TIF、TIFF 与 JPG/PNG/BMP 一样进入预处理并产出完整运行。"""
    formats = {
        "sample.webp": "WEBP",
        "sample.tif": "TIFF",
        "sample.tiff": "TIFF",
    }
    params = PreprocessParams(blur_threshold=0.0, min_contrast=0.0, min_side=1)
    for filename, image_format in formats.items():
        image_path = tmp_path / filename
        Image.fromarray(_dot_image()).save(image_path, format=image_format)
        outcome = preprocess_path(image_path, params=params, dataset="demo")
        assert outcome.summary["images"] == 1
        assert outcome.summary["ok"] == 1
        assert outcome.report_path.is_file()
        assert (outcome.run_dir / "after" / "sample_gray.png").is_file()
