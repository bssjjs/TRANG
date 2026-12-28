"""COCO 读写：bbox 是左上角加宽高；官方与 Roboflow 摆法；多边形、关键点、crowd；状态与出错提示。"""

import json

import pytest

from odplatform.data.convert.registry import READERS, WRITERS
from odplatform.data.convert.service import convert_dataset, new_dataset_config
from odplatform.data.core.config import load_dataset_config
from odplatform.data.core.errors import AnnotationError
from odplatform.data.core.manifest import read_manifest
from odplatform.data.core.model import Box, Obj, Sample


def image_entry(image_id, file_name, width=64, height=48):
    """COCO 的图片条目。"""
    return {"id": image_id, "file_name": file_name, "width": width, "height": height}


def annotation_entry(annotation_id, image_id, bbox, category_id=1, **extra):
    """COCO 的标注条目；extra 可加 iscrowd、segmentation、keypoints。"""
    return {
        "id": annotation_id,
        "image_id": image_id,
        "category_id": category_id,
        "bbox": bbox,
        **extra,
    }


def write_coco(path, images, annotations=(), categories=None):
    """把一份 COCO JSON 写到 path。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "images": list(images),
        "annotations": list(annotations),
        "categories": list(categories or [{"id": 1, "name": "helmet"}]),
    }
    path.write_text(json.dumps(document), encoding="utf-8")


def test_coco_bbox_is_top_left_plus_width_and_height(tmp_path, make_image):
    """COCO 的 bbox 是 [x, y, 宽, 高]，读成左上、右下两个角点。"""
    make_image(tmp_path / "images" / "a.jpg", size=(64, 48))
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "a.jpg")],
        [annotation_entry(1, 1, [10, 6, 20, 14])],
    )
    [sample] = READERS.get("coco")(tmp_path).samples
    assert sample == Sample("a.jpg", 64, 48, "labeled", (Obj("helmet", Box(10, 6, 30, 20)),))


def test_coco_polygons_keypoints_and_crowd(tmp_path, make_image):
    """categores 的编号按 id 对应；iscrowd、多边形、关键点都保留，类别表的 id 不要求连续。"""
    make_image(tmp_path / "images" / "a.jpg", size=(64, 48))
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "a.jpg")],
        [
            annotation_entry(
                1,
                1,
                [10, 5, 20, 20],
                category_id=7,
                iscrowd=1,
                segmentation=[[10, 5, 30, 5, 20, 25]],
                keypoints=[12, 8, 2, 28, 8, 1, 0, 0, 0],
            )
        ],
        categories=[{"id": 7, "name": "a"}],
    )
    [sample] = READERS.get("coco")(tmp_path).samples
    expected = Obj(
        "a",
        Box(10, 5, 30, 25),
        crowd=True,
        polygons=((10, 5, 30, 5, 20, 25),),
        keypoints=((12, 8, 2), (28, 8, 1), (0, 0, 0)),
    )
    assert sample.objects == (expected,)


def test_coco_three_statuses(tmp_path, make_image):
    """JSON 里列了但没有标注是“无目标”；没被任何 JSON 提到按 missing_label 解释，默认“未标注”。"""
    make_image(tmp_path / "images" / "empty.jpg")
    make_image(tmp_path / "images" / "nolabel.jpg")
    write_coco(tmp_path / "annotations.json", [image_entry(1, "empty.jpg")])
    read = READERS.get("coco")
    assert [(s.id, s.status) for s in read(tmp_path).samples] == [
        ("empty.jpg", "no_objects"),
        ("nolabel.jpg", "unlabeled"),
    ]
    assert [s.status for s in read(tmp_path, missing_label="no_objects").samples] == [
        "no_objects",
        "no_objects",
    ]


@pytest.mark.parametrize(
    ("image_path", "json_path", "file_name", "sample_id"),
    [
        ("images/a.jpg", "annotations.json", "a.jpg", "a.jpg"),  # 标准
        ("images/a.jpg", "annotations.json", "images/a.jpg", "a.jpg"),  # file_name 带 images
        ("train/a.jpg", "train/_annotations.coco.json", "a.jpg", "train/a.jpg"),  # Roboflow
        (
            "train2017/a.jpg",
            "annotations/instances_train2017.json",
            "a.jpg",
            "train2017/a.jpg",
        ),  # 官方
        (
            "v3/train2017/a.jpg",
            "v3/annotations/instances_train2017.json",
            "a.jpg",
            "v3/train2017/a.jpg",
        ),
        (
            "train2017/a.jpg",
            "annotations/instances_train2017.json",
            "train2017/a.jpg",
            "train2017/a.jpg",
        ),
    ],
)
def test_coco_layouts(tmp_path, make_image, image_path, json_path, file_name, sample_id):
    """标准、Roboflow、官方 COCO，以及外面多套一层文件夹，都能直接读。"""
    make_image(tmp_path / image_path, size=(64, 48))
    write_coco(
        tmp_path / json_path, [image_entry(1, file_name)], [annotation_entry(1, 1, [10, 6, 20, 14])]
    )
    [sample] = READERS.get("coco")(tmp_path).samples
    assert sample == Sample(sample_id, 64, 48, "labeled", (Obj("helmet", Box(10, 6, 30, 20)),))


def test_coco_two_splits_with_same_file_names_use_their_own_json(tmp_path, make_image):
    """train 和 valid 里的文件都叫 a.jpg：各自 JSON 在各自目录，不能配串。"""
    make_image(tmp_path / "train" / "a.jpg", size=(64, 48))
    make_image(tmp_path / "valid" / "a.jpg", size=(64, 48))
    write_coco(
        tmp_path / "train" / "_annotations.coco.json",
        [image_entry(1, "a.jpg")],
        [annotation_entry(1, 1, [10, 6, 20, 14])],
    )
    write_coco(
        tmp_path / "valid" / "_annotations.coco.json",
        [image_entry(1, "a.jpg")],
        [annotation_entry(1, 1, [1, 2, 4, 5])],
    )
    samples = READERS.get("coco")(tmp_path).samples
    assert [(s.id, s.objects[0].box) for s in samples] == [
        ("train/a.jpg", Box(10, 6, 30, 20)),
        ("valid/a.jpg", Box(1, 2, 5, 7)),
    ]


def test_coco_official_two_splits_with_same_file_names_use_their_own_json(tmp_path, make_image):
    """官方摆法：instances_train2017.json 和 instances_val2017.json 都引用 000001.jpg，按文件名里的划分名配对。"""
    for split in ("train2017", "val2017"):
        make_image(tmp_path / split / "000001.jpg", size=(64, 48))
    write_coco(
        tmp_path / "annotations" / "instances_train2017.json",
        [image_entry(1, "000001.jpg")],
        [annotation_entry(1, 1, [10, 6, 20, 14])],
    )
    write_coco(
        tmp_path / "annotations" / "instances_val2017.json",
        [image_entry(1, "000001.jpg")],
        [annotation_entry(1, 1, [1, 2, 4, 5])],
    )
    samples = READERS.get("coco")(tmp_path).samples
    assert [(s.id, s.objects[0].box) for s in samples] == [
        ("train2017/000001.jpg", Box(10, 6, 30, 20)),
        ("val2017/000001.jpg", Box(1, 2, 5, 7)),
    ]


def test_coco_portrait_photo_boxes_follow_exif(tmp_path, make_image):
    """竖拍照片：JSON 按文件像素方向（64×48）声明和标注时，框变换到显示方向（48×64）。"""
    make_image(tmp_path / "images" / "p.jpg", size=(64, 48), orientation=6)
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "p.jpg")],
        [annotation_entry(1, 1, [10, 5, 20, 10])],
    )
    [sample] = READERS.get("coco")(tmp_path).samples
    assert (sample.width, sample.height) == (48, 64)
    assert sample.objects[0].box == Box(33, 10, 43, 30)  # 方向 6：x' = H - y，y' = x


def test_coco_writer_round_trips_shapes_and_reports_difficult(tmp_path, make_image, task_objects):
    """COCO 装得下多边形和关键点；crowd 往返保留；difficult 装不下，要提示丢了几处。"""
    make_image(tmp_path / "raw" / "a.jpg", size=(64, 48))
    objects = (
        task_objects["segment"],
        task_objects["pose"],
        Obj("a", Box(10, 5, 30, 25), crowd=True, difficult=True),
    )
    samples = [Sample("a.jpg", 64, 48, "labeled", objects)]
    notes = WRITERS.get("coco")(samples, tmp_path / "out", classes=("a",), images=tmp_path / "raw")
    assert notes == ["COCO 没有 difficult（难以辨认）标记，已丢弃 1 处"]
    back = READERS.get("coco")(tmp_path / "out").samples
    assert back == [
        Sample(
            "a.jpg",
            64,
            48,
            "labeled",
            (
                task_objects["segment"],
                task_objects["pose"],
                Obj("a", Box(10, 5, 30, 25), crowd=True),
            ),
        )
    ]


def test_coco_writer_uses_standard_layout(tmp_path, demo_dataset):
    """写出到 images/ 和 annotations.json；未标注的图只复制图片、不写进 JSON；类别从 1 编号。"""
    images, samples = demo_dataset
    out = tmp_path / "out"
    notes = WRITERS.get("coco")(samples, out, classes=("helmet", "head"), images=images)
    assert notes == []
    data = json.loads((out / "annotations.json").read_text(encoding="utf-8"))
    assert [item["file_name"] for item in data["images"]] == [
        "site01/cam1_0001.jpg",
        "site01/cam1_0002.jpg",
        "site02/cam2_0001.jpg",
        "site02/portrait.jpg",
    ]
    assert data["categories"] == [{"id": 1, "name": "helmet"}, {"id": 2, "name": "head"}]
    assert all(item["id"] == index + 1 for index, item in enumerate(data["images"]))
    assert {item["category_id"] for item in data["annotations"]} == {1, 2}
    assert (out / "images" / "site02" / "unlabeled.jpg").exists()


@pytest.mark.parametrize(("width", "height"), [(64, 48), (48, 64)])
def test_coco_declared_size_chooses_direction(tmp_path, make_image, width, height):
    """声明的尺寸是显示方向时框原样保留；与图片两个方向都对不上时报错。"""
    make_image(tmp_path / "images" / "p.jpg", size=(64, 48), orientation=6)
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "p.jpg", width=width, height=height)],
        [annotation_entry(1, 1, [10, 5, 20, 10])],
    )
    if (width, height) == (48, 64):
        [sample] = READERS.get("coco")(tmp_path).samples
        assert sample.objects[0].box == Box(10, 5, 30, 15)
    else:
        [sample] = READERS.get("coco")(tmp_path).samples
        assert sample.objects[0].box == Box(33, 10, 43, 30)


def test_coco_declared_size_mismatch_names_the_file(tmp_path, make_image):
    """声明的尺寸和图片对不上：报 AnnotationError，说清是哪个 JSON。"""
    make_image(tmp_path / "images" / "a.jpg", size=(64, 48))
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "a.jpg", width=30, height=40)],
        [annotation_entry(1, 1, [10, 5, 20, 10])],
    )
    with pytest.raises(AnnotationError, match=r"annotations\.json") as info:
        READERS.get("coco")(tmp_path)
    assert "对不上" in info.value.message


@pytest.mark.parametrize(
    ("bbox", "match"),
    [
        ([10, 5, 20], "bbox"),
        ("10,5,20,10", "bbox"),
        ([10, 5, "x", 10], "bbox"),
    ],
)
def test_coco_broken_bbox_is_a_user_error(tmp_path, make_image, bbox, match):
    """bbox 不是四个数：报 AnnotationError，说清是哪个文件、哪个标注。"""
    make_image(tmp_path / "images" / "a.jpg")
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "a.jpg")],
        [annotation_entry(3, 1, bbox)],
    )
    with pytest.raises(AnnotationError, match=match) as info:
        READERS.get("coco")(tmp_path)
    assert "annotations.json" in info.value.message
    assert "标注 3" in info.value.message


def test_coco_category_not_in_table_is_an_error(tmp_path, make_image):
    """标注的 category_id 不在 categories 里：报错，不悄悄当成别的类别。"""
    make_image(tmp_path / "images" / "a.jpg")
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "a.jpg")],
        [annotation_entry(1, 1, [10, 5, 20, 10], category_id=9)],
    )
    with pytest.raises(AnnotationError, match=r"category_id 9"):
        READERS.get("coco")(tmp_path)


def test_coco_unmatched_image_and_orphan_annotation(tmp_path, make_image):
    """JSON 提到的图片找不到、或标注指向不存在的图片：报错并说清名字。"""
    make_image(tmp_path / "images" / "a.jpg")
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "ghost.jpg")],
        [annotation_entry(1, 1, [10, 5, 20, 10])],
    )
    with pytest.raises(AnnotationError, match=r"ghost\.jpg") as info:
        READERS.get("coco")(tmp_path)
    assert "annotations.json" in info.value.message

    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "a.jpg")],
        [annotation_entry(1, 2, [10, 5, 20, 10])],
    )
    with pytest.raises(AnnotationError, match=r"image_id 2") as info:
        READERS.get("coco")(tmp_path)
    assert "images" in info.value.message


def test_coco_two_annotations_claiming_one_image_is_an_error(tmp_path, make_image):
    """两份 JSON 都标注同一张图片：报错，不能随便选一份。"""
    make_image(tmp_path / "images" / "a.jpg")
    entry = image_entry(1, "a.jpg")
    write_coco(tmp_path / "annotations.json", [entry], [annotation_entry(1, 1, [10, 5, 20, 10])])
    write_coco(tmp_path / "more.json", [entry], [annotation_entry(1, 1, [1, 2, 4, 4])])
    with pytest.raises(AnnotationError, match=r"a\.jpg") as info:
        READERS.get("coco")(tmp_path)
    assert "多份" in info.value.message


def test_coco_category_tables_must_agree(tmp_path, make_image):
    """两份 JSON 的类别表不一致：报错，说清差在哪两个文件。"""
    make_image(tmp_path / "images" / "a.jpg")
    make_image(tmp_path / "images" / "b.jpg")
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "a.jpg")],
        [annotation_entry(1, 1, [10, 5, 20, 10])],
        categories=[{"id": 1, "name": "helmet"}],
    )
    write_coco(
        tmp_path / "more.json",
        [image_entry(1, "b.jpg")],
        [annotation_entry(1, 1, [10, 5, 20, 10])],
        categories=[{"id": 1, "name": "head"}],
    )
    with pytest.raises(AnnotationError, match="类别表不一致") as info:
        READERS.get("coco")(tmp_path)
    assert "annotations.json" in info.value.message
    assert "more.json" in info.value.message


def test_coco_wrong_format_is_an_error_not_unlabeled(tmp_path, make_image):
    """把只有 LabelMe JSON 的数据当成 COCO：报错并说出目录里有几个 .json。"""
    make_image(tmp_path / "images" / "a.jpg")
    (tmp_path / "a.json").write_text(
        json.dumps({"imageWidth": 64, "imageHeight": 48, "shapes": []}), encoding="utf-8"
    )
    with pytest.raises(AnnotationError, match=r"1 个 \.json"):
        READERS.get("coco")(tmp_path)


def test_coco_broken_json_is_a_user_error(tmp_path, make_image):
    """写坏的 JSON：报 AnnotationError，带文件名和行号。"""
    make_image(tmp_path / "images" / "a.jpg")
    (tmp_path / "annotations.json").write_text("{", encoding="utf-8")
    with pytest.raises(AnnotationError, match=r"annotations\.json") as info:
        READERS.get("coco")(tmp_path)
    assert "JSON" in info.value.message


def test_coco_incomplete_document_is_a_user_error(tmp_path, make_image):
    """JSON 提到了 COCO 的键但结构不完整：报错，不悄悄当成“全部未标注”。"""
    make_image(tmp_path / "images" / "a.jpg")
    (tmp_path / "annotations.json").write_text(json.dumps({"images": []}), encoding="utf-8")
    with pytest.raises(AnnotationError, match=r"annotations\.json") as info:
        READERS.get("coco")(tmp_path)
    assert "不是完整的 COCO 标注" in info.value.message


def test_coco_ambiguous_basename_is_an_error(tmp_path, make_image):
    """不同子目录有同名图片，JSON 只写 a.jpg 且不在能判断的目录里：报错，不猜。"""
    make_image(tmp_path / "x" / "a.jpg")
    make_image(tmp_path / "y" / "a.jpg")
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "a.jpg")],
        [annotation_entry(1, 1, [10, 5, 20, 10])],
    )
    with pytest.raises(AnnotationError, match=r"多个同名|多张图片") as info:
        READERS.get("coco")(tmp_path)
    assert "annotations.json" in info.value.message


def test_coco_missing_bbox_is_a_user_error(tmp_path, make_image):
    """标注没有 bbox：报错并说清是哪个标注。"""
    make_image(tmp_path / "images" / "a.jpg")
    write_coco(
        tmp_path / "annotations.json",
        [image_entry(1, "a.jpg")],
        [{"id": 5, "image_id": 1, "category_id": 1}],
    )
    with pytest.raises(AnnotationError, match="bbox") as info:
        READERS.get("coco")(tmp_path)
    assert "标注 5" in info.value.message


def test_coco_convert_command_path(workspace, raw_voc):
    """原 VOC 数据转换成 COCO：样本清单不变，写出的 COCO 能原样读回，并保留未标注图片。"""
    result = convert_dataset(load_dataset_config("helmet"), "coco")
    assert result.statuses == {"labeled": 3, "no_objects": 1, "unlabeled": 1}
    assert result.classes == {"helmet": 2, "head": 2}
    assert result.notes == []
    assert result.output == workspace / "data" / "processed" / "helmet" / "convert" / "coco"
    assert read_manifest(result.manifest) == raw_voc
    assert (result.output / "annotations.json").is_file()
    assert (result.output / "images" / "site02" / "unlabeled.jpg").is_file()
    assert READERS.get("coco")(result.output).samples == raw_voc


def test_new_config_from_coco_data(workspace, demo_dataset):
    """从 COCO 原始数据生成配置初稿：读出类别统计，生成的配置能直接转换回 YOLO 并读回。"""
    images, samples = demo_dataset
    WRITERS.get("coco")(
        samples, workspace / "data" / "raw" / "helmet", classes=("helmet", "head"), images=images
    )
    result = new_dataset_config("helmet", "coco")
    assert result.created and result.classes == ["head", "helmet"]
    cfg = load_dataset_config("helmet")
    converted = convert_dataset(cfg, "yolo")
    assert read_manifest(converted.manifest) == samples
    assert READERS.get("yolo")(converted.output).samples == samples
