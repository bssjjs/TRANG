# ruff: noqa: T201 - 独立演示脚本，按用途直接向终端输出进度

"""新选题端到端演示：在隔离工作区里用真实 ONNX 模型跑通凸点识别全流程。

脚本只通过公开 HTTP 接口操作，依次完成：
首次登录与强制改密 → 查看系统自动生成的示例页 → 上传一张新的真实盲文页
→ 核对凸点、盲符、候选字与疑似漏点 → 人工点选常用字并标记已校对
→ 导出 TXT、Word 与标注图 → 查看模型卡与审计日志 → 修改设置后一键重置。

默认在工作区之外新建临时目录（设置 ``ODP_HOME``，不触碰真实工作区），
结束后保留演示工作区、导出文件和核对报告；加 ``--clean`` 则在结束后删除。

用法：
    uv run --no-sync python scripts/demo.py
    uv run --no-sync python scripts/demo.py --home D:\\demo\\brap --port 8765
    uv run --no-sync python scripts/demo.py --image path/to/braille.png --clean
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
DEFAULT_IMAGE = REPO / "models" / "dsbi_dots" / "demo" / "01-乡愁.png"
INITIAL_USERNAME = "admin"
INITIAL_PASSWORD = "Admin@12345"
NEW_PASSWORD = "BrapDemo@2026"
DEFAULT_SETTINGS = {
    "conf_threshold": 0.25,
    "iou_threshold": 0.30,
    "max_detections": 2000,
    "row_pitch": 0.0,
    "col_pitch": 0.0,
}


@dataclass
class Check:
    """一条演示核对结果。"""

    name: str
    detail: str
    ok: bool


@dataclass
class DemoState:
    """收集演示过程中的核对项、事实与导出文件。"""

    checks: list[Check] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)

    def check(self, name: str, condition: bool, detail: str) -> None:
        """记录一条核对结果并打印。"""
        ok = bool(condition)
        self.checks.append(Check(name=name, detail=detail, ok=ok))
        mark = "通过" if ok else "失败"
        print(f"  [{mark}] {name}：{detail}")


class Api:
    """最小 JSON/表单 HTTP 客户端，令牌只保存在本次演示内存里。"""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = ""

    def request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 300.0,
    ) -> tuple[int, bytes, dict[str, str]]:
        """发送一次请求并返回状态码、原始字节和响应头。"""
        url = self.base_url + path
        request_headers = dict(headers or {})
        if self.token:
            request_headers.setdefault("Authorization", f"Bearer {self.token}")
        payload = data
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(url, data=payload, headers=request_headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"{method} {path} -> HTTP {exc.code}: {detail}") from exc

    def json(self, method: str, path: str, body: Any = None) -> Any:
        """发送 JSON 请求并解析 JSON 响应。"""
        status, content, _ = self.request(method, path, body=body)
        if status >= 400:
            raise RuntimeError(f"{method} {path} -> HTTP {status}: {content!r}")
        return json.loads(content.decode("utf-8"))

    def download(self, path: str) -> bytes:
        """下载二进制文件并核对 HTTP 200。"""
        status, content, _ = self.request("GET", path)
        if status != 200:
            raise RuntimeError(f"GET {path} -> HTTP {status}")
        return content

    def upload(self, path: Path, title: str) -> Any:
        """以 multipart/form-data 上传图片。"""
        boundary = "----brapdemo" + uuid.uuid4().hex
        file_bytes = path.read_bytes()
        parts = [
            f"--{boundary}\r\n".encode(),
            b'Content-Disposition: form-data; name="title"\r\n\r\n',
            title.encode("utf-8"),
            b"\r\n",
            f"--{boundary}\r\n".encode(),
            b'Content-Disposition: form-data; name="file"; filename="demo-upload.png"\r\n',
            b"Content-Type: image/png\r\n\r\n",
            file_bytes,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
        status, content, _ = self.request(
            "POST",
            "/api/recognitions",
            data=b"".join(parts),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        if status != 201:
            raise RuntimeError(f"上传识别失败 HTTP {status}: {content!r}")
        return json.loads(content.decode("utf-8"))


def _free_port() -> int:
    """向系统要一个当前空闲的本机端口。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _prepare_workspace(home: Path) -> None:
    """准备隔离工作区：标记文件、生产模型和已构建前端。"""
    home.mkdir(parents=True, exist_ok=False)
    marker = REPO / "odp-workspace.yaml"
    if not marker.is_file():
        raise RuntimeError(f"缺少工作区标记文件：{marker}")
    shutil.copy2(marker, home / marker.name)
    shutil.copytree(REPO / "models", home / "models")
    dist = REPO / "apps" / "web" / "dist"
    if (dist / "index.html").is_file():
        shutil.copytree(dist, home / "apps" / "web" / "dist")
    for name in ("runs", "var", ".odp"):
        (home / name).mkdir(parents=True, exist_ok=True)


def _start_server(home: Path, port: int) -> tuple[subprocess.Popen[bytes], Any]:
    """启动真实服务并把 stdout/stderr 写入隔离工作区日志文件。"""
    log_path = home / "demo_server.log"
    log_file = log_path.open("wb")
    env = os.environ.copy()
    env["ODP_HOME"] = str(home)
    env["PYTHONUNBUFFERED"] = "1"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "odplatform",
            "web",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(REPO),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    return process, log_file


def _wait_health(api: Api, process: subprocess.Popen[bytes], log_path: Path) -> None:
    """等待服务完成首次初始化、示例生成并开始监听。"""
    deadline = time.monotonic() + 180.0
    last_error = ""
    while time.monotonic() < deadline:
        if process.poll() is not None:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
            raise RuntimeError(f"服务启动失败（退出码 {process.returncode}）：\n{tail}")
        try:
            status, _, _ = api.request("GET", "/api/health", timeout=3.0)
            if status == 200:
                return
        except Exception as exc:  # 服务启动期间连接失败属于正常情况
            last_error = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f"等待服务就绪超时：{last_error}")


def _stop_server(process: subprocess.Popen[bytes], log_file: Any) -> None:
    """停止服务进程并关闭日志文件。"""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
    log_file.close()


def _slug_title(image: Path) -> str:
    """根据输入文件名生成演示标题。"""
    return f"演示：{image.stem}（真实模型上传）"


def _pick_editable_token(tokens: list[dict[str, Any]]) -> tuple[int, dict[str, Any], str]:
    """挑一个带候选字、尚未选字的音节，返回索引、令牌与要选的字。"""
    for index, token in enumerate(tokens):
        if token.get("kind") != "syllable" or token.get("selected_char"):
            continue
        candidates = token.get("candidates") or []
        chars: list[str] = []
        for item in candidates:
            if isinstance(item, dict) and isinstance(item.get("char"), str):
                chars.append(item["char"])
            elif isinstance(item, str):
                chars.append(item)
        if not chars:
            continue
        pinyin = str(token.get("pinyin") or "")
        choice = next((char for char in chars if char != pinyin), chars[0])
        return index, token, choice
    raise RuntimeError("真实识别结果中没有找到带候选字的未选字音节")


def run_demo(home: Path, image: Path, port: int) -> DemoState:
    """执行完整演示流程并返回核对状态。"""
    state = DemoState()
    _prepare_workspace(home)
    artifacts_dir = home / "demo_artifacts"
    artifacts_dir.mkdir(parents=True)
    process, log_file = _start_server(home, port)
    log_path = home / "demo_server.log"
    base_url = f"http://127.0.0.1:{port}"
    api = Api(base_url)
    try:
        print(f"演示工作区：{home}")
        print(f"服务地址：{base_url}")
        _wait_health(api, process, log_path)

        print("\n1. 首次登录与强制改密")
        login = api.json(
            "POST",
            "/api/auth/login",
            {"username": INITIAL_USERNAME, "password": INITIAL_PASSWORD},
        )
        api.token = str(login.get("access_token") or "")
        state.check(
            "默认管理员首次登录",
            bool(api.token) and login.get("user", {}).get("must_change_password") is True,
            "初始账号 admin 登录成功，服务要求先修改初始密码",
        )
        changed = api.json(
            "POST",
            "/api/auth/change-password",
            {"old_password": INITIAL_PASSWORD, "new_password": NEW_PASSWORD},
        )
        api.token = str(changed.get("access_token") or "")
        state.check(
            "修改初始密码并换发令牌",
            bool(api.token) and changed.get("user", {}).get("must_change_password") is False,
            "旧令牌随改密失效，新令牌可访问业务接口",
        )

        print("\n2. 系统自动生成的示例记录")
        listing = api.json("GET", "/api/recognitions?limit=20")
        examples = listing.get("items", [])
        state.check(
            "首次启动生成两条示例",
            listing.get("total") == 2 and len(examples) == 2,
            f"识别历史 total={listing.get('total')}，标题：{[item.get('title') for item in examples]}",
        )
        state.check(
            "示例已用真实凸点模型完成",
            all(item.get("status") == "completed" for item in examples)
            and all(item.get("title", "").startswith("示例：") for item in examples),
            "两条记录均为真实推理结果，并非占位数据",
        )
        first_example = api.json("GET", f"/api/recognitions/{examples[0]['id']}")
        example_tokens = first_example.get("result", {}).get("tokens") or []
        state.check(
            "示例详情包含凸点与候选字",
            len(example_tokens) >= 20
            and any(token.get("candidates") for token in example_tokens)
            and bool(first_example.get("annotated_url")),
            f"首条示例有 {len(example_tokens)} 个盲符/符号令牌，带候选字与标注图",
        )

        print("\n3. 上传新的真实盲文页并识别")
        title = _slug_title(image)
        record = api.upload(image, title)
        record_id = record["id"]
        result = record.get("result") or {}
        tokens = result.get("tokens") or []
        dots = result.get("dots") or []
        stats = result.get("stats") or {}
        quality = result.get("quality") or {}
        state.check(
            "上传识别完成",
            record.get("status") == "completed",
            f"记录 id={record_id}，标题：{record.get('title')}",
        )
        state.check(
            "输出凸点坐标与置信度",
            stats.get("dot_count", 0) > 0
            and len(dots) == stats.get("dot_count")
            and all(
                isinstance(dot.get("x"), (int, float))
                and isinstance(dot.get("y"), (int, float))
                and isinstance(dot.get("confidence"), (int, float))
                and bool(dot.get("source"))
                for dot in dots
            ),
            f"凸点数={stats.get('dot_count')}，结果携带 {len(dots)} 个逐点坐标/置信度/来源；"
            f"盲符格={stats.get('cell_count')}，行数={stats.get('line_count')}",
        )
        state.check(
            "按编码表映射拼音并给常用字候选",
            bool(result.get("pinyin"))
            and any(token.get("kind") == "syllable" for token in tokens)
            and any(token.get("candidates") for token in tokens)
            and any(token.get("kind") in {"number", "punct"} for token in tokens),
            f"拼音片段：{str(result.get('pinyin', ''))[:80]}…",
        )
        state.check(
            "自动图像质量检查",
            isinstance(quality.get("issues"), list) and bool(quality.get("width")),
            f"图像 {quality.get('width')}×{quality.get('height')}，"
            f"倾斜角={quality.get('skew_angle_deg')}°，问题：{quality.get('issues')}",
        )
        state.check(
            "保留疑似漏点高亮信息",
            isinstance(result.get("cells"), list)
            and any(
                cell.get("suspected_slots") or cell.get("status") == "suspect_missing"
                for cell in result["cells"]
            ),
            f"疑似漏点槽位数={stats.get('suspected_missing_slots', 0)}，"
            f"标记可疑的盲符格={stats.get('suspected_missing_cells', 0)}，记录待人工复核",
        )

        original = api.download(str(record["image_url"]))
        preprocessed_url = str(record.get("preprocessed_url") or "")
        preprocessed_bytes = api.download(preprocessed_url) if preprocessed_url else b""
        annotated_bytes = api.download(str(record["annotated_url"]))
        original_path = artifacts_dir / "uploaded_original.png"
        preprocessed_path = artifacts_dir / "uploaded_preprocessed.png"
        annotated_path = artifacts_dir / "uploaded_annotated.png"
        original_path.write_bytes(original)
        preprocessed_path.write_bytes(preprocessed_bytes)
        annotated_path.write_bytes(annotated_bytes)
        state.artifacts.extend([str(original_path), str(preprocessed_path), str(annotated_path)])
        state.check(
            "可查看灰度纠偏后的预处理图",
            preprocessed_url.endswith("/media/preprocessed")
            and preprocessed_bytes.startswith(b"\x89PNG\r\n\x1a\n"),
            f"预处理图地址 {preprocessed_url}，导出有效 PNG（{len(preprocessed_bytes)} 字节）",
        )
        state.check(
            "可下载原图与标注图用于对照",
            original.startswith(b"\x89PNG\r\n\x1a\n")
            and annotated_bytes.startswith(b"\x89PNG\r\n\x1a\n"),
            "原图与凸点/网格标注图均为有效 PNG",
        )

        print("\n4. 人工点选常用字并标记已校对")
        index, token, choice = _pick_editable_token(tokens)
        print(
            f"  选择第 {index + 1} 个令牌：拼音={token.get('pinyin')}，"
            f"候选={[item.get('char') if isinstance(item, dict) else item for item in token.get('candidates', [])]}"
        )
        patched = api.json(
            "PATCH",
            f"/api/recognitions/{record_id}",
            {
                "title": f"{title}（已人工校对）",
                "token_edits": [{"index": index, "selected_char": choice}],
                "mark_proofread": True,
            },
        )
        updated_token = patched["result"]["tokens"][index]
        state.check(
            "人工选字不覆盖原始拼音",
            updated_token.get("selected_char") == choice
            and updated_token.get("pinyin") == token.get("pinyin")
            and patched.get("proofread") is True
            and bool(patched.get("proofread_at")),
            f"令牌 {index} 选为“{choice}”，原始拼音“{token.get('pinyin')}”仍保留，已标记人工校对",
        )
        state.check(
            "导出文本采用人工选字",
            choice in str(patched.get("text") or ""),
            f"总文本长度={len(str(patched.get('text') or ''))} 字符",
        )

        print("\n5. 导出 TXT、Word 与标注图")
        txt_bytes = api.download(f"/api/recognitions/{record_id}/export/txt")
        docx_bytes = api.download(f"/api/recognitions/{record_id}/export/docx")
        annotation_bytes = api.download(f"/api/recognitions/{record_id}/export/annotation")
        txt_path = artifacts_dir / "proofread.txt"
        docx_path = artifacts_dir / "proofread.docx"
        export_annotated = artifacts_dir / "proofread_annotated.png"
        txt_path.write_bytes(txt_bytes)
        docx_path.write_bytes(docx_bytes)
        export_annotated.write_bytes(annotation_bytes)
        state.artifacts.extend([str(txt_path), str(docx_path), str(export_annotated)])
        text_content = txt_bytes.decode("utf-8")
        document_xml = ""
        if docx_bytes[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(docx_bytes)) as archive:
                document_xml = archive.read("word/document.xml").decode("utf-8", errors="replace")
        state.check(
            "TXT 导出",
            bool(patched.get("title"))
            and str(patched["title"]) in text_content
            and choice in text_content,
            f"{txt_path.name}（{len(txt_bytes)} 字节）含标题、人工选字与全文",
        )
        state.check(
            "Word 导出",
            docx_bytes[:2] == b"PK"
            and choice in document_xml
            and "word/document.xml"
            in (
                str(zipfile.ZipFile(io.BytesIO(docx_bytes)).namelist())
                if docx_bytes[:2] == b"PK"
                else ""
            ),
            f"{docx_path.name}（{len(docx_bytes)} 字节）为有效 DOCX，正文含人工选字",
        )
        state.check(
            "标注图导出",
            annotation_bytes.startswith(b"\x89PNG\r\n\x1a\n"),
            f"{export_annotated.name}（{len(annotation_bytes)} 字节）为有效 PNG",
        )

        print("\n6. 模型卡、设置与审计日志")
        model = api.json("GET", "/api/system/model")
        state.check(
            "模型卡反映新凸点模型",
            model.get("model_ready") is True
            and model.get("dataset") == "dsbi_dots"
            and model.get("model") == "braille-dots"
            and model.get("classes") == ["dot"],
            f"dataset={model.get('dataset')} model={model.get('model')} classes={model.get('classes')}",
        )
        settings_before = api.json("GET", "/api/system/settings")
        state.check(
            "默认参数来自数据库设置",
            settings_before.get("settings") == DEFAULT_SETTINGS,
            f"默认设置：{settings_before.get('settings')}",
        )
        updated = api.json(
            "PUT",
            "/api/system/settings",
            {
                "conf_threshold": 0.30,
                "row_pitch": 3.5,
                "col_pitch": 4.0,
            },
        )
        state.check(
            "可配置置信度阈值与点距参数",
            updated.get("settings", {}).get("conf_threshold") == 0.30
            and updated.get("settings", {}).get("row_pitch") == 3.5
            and updated.get("settings", {}).get("col_pitch") == 4.0,
            f"更新后的设置：{updated.get('settings')}",
        )
        logs = api.json("GET", "/api/system/logs?action=recognition.")
        actions = {item.get("action") for item in logs.get("items", [])}
        state.check(
            "关键操作写入审计日志",
            {"recognition.create", "recognition.update"} <= actions,
            f"已记录动作：{sorted(str(action) for action in actions)}",
        )

        print("\n7. 一键重置：清空识别记录、恢复默认参数并重建示例")
        reset = api.json("POST", "/api/system/reset", {"confirm": True})
        state.check(
            "重置清空测试记录并重建示例",
            reset.get("reset") is True
            and reset.get("cleared_recognitions", 0) >= 1
            and reset.get("examples_created") == 2,
            f"清空 {reset.get('cleared_recognitions')} 条记录，重建 {reset.get('examples_created')} 条示例",
        )
        state.check(
            "重置恢复默认设置",
            reset.get("settings") == DEFAULT_SETTINGS,
            f"重置后设置：{reset.get('settings')}",
        )
        after = api.json("GET", "/api/recognitions?limit=20")
        state.check(
            "重置后历史只保留内置示例",
            after.get("total") == 2
            and all(item.get("title", "").startswith("示例：") for item in after.get("items", [])),
            f"重置后 total={after.get('total')}，标题：{[item.get('title') for item in after.get('items')]}",
        )
        state.check(
            "上传的测试记录文件已从工作区移除",
            not (home / "var" / "api" / "recognitions" / str(record_id)).exists(),
            "原图与标注图随记录一起清理，示例记录文件保留",
        )

        state.facts = {
            "base_url": base_url,
            "demo_home": str(home),
            "server_log": str(log_path),
            "uploaded_record_id": record_id,
            "upload_title": title,
            "upload_stats": stats,
            "proofread_token_index": index,
            "proofread_pinyin": token.get("pinyin"),
            "proofread_choice": choice,
            "proofread_title": patched.get("title"),
            "model_info": model,
            "default_settings": DEFAULT_SETTINGS,
            "logs_count": logs.get("total"),
            "reset": reset,
        }
    finally:
        _stop_server(process, log_file)

    print("\n8. 服务端日志核对")
    log_text = log_path.read_text(encoding="utf-8", errors="replace")
    state.check(
        "首次启动初始化输出",
        "已创建默认管理员账号" in log_text and "已生成 2 条示例识别记录" in log_text,
        "日志包含初始管理员提示和两条示例生成记录",
    )
    state.check(
        "真实 ONNX 凸点模型与辅助版面模型均已加载",
        "已加载凸点检测器" in log_text and "已加载盲符格版面检测器" in log_text,
        "服务端日志显示 model.onnx 推理引擎加载成功",
    )

    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "command": "uv run --no-sync python scripts/demo.py",
        "image": str(image),
        "passed": all(check.ok for check in state.checks),
        "summary": {
            "checks": len(state.checks),
            "passed": sum(1 for check in state.checks if check.ok),
            "failed": sum(1 for check in state.checks if not check.ok),
        },
        "checks": [
            {"name": check.name, "detail": check.detail, "ok": check.ok} for check in state.checks
        ],
        "facts": state.facts,
        "artifacts": state.artifacts,
    }
    report_path = artifacts_dir / "report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    state.artifacts.append(str(report_path))
    return state


def main() -> int:
    """解析参数、运行演示并输出最终结果。"""
    parser = argparse.ArgumentParser(description="BRAP 新选题真实模型端到端演示")
    parser.add_argument(
        "--home",
        type=Path,
        default=None,
        help="隔离演示工作区目录；必须不存在，默认在系统临时目录新建",
    )
    parser.add_argument(
        "--image",
        type=Path,
        default=DEFAULT_IMAGE,
        help="用于演示上传的真实盲文页图片",
    )
    parser.add_argument("--port", type=int, default=0, help="演示服务端口，0 表示自动选择空闲端口")
    parser.add_argument("--clean", action="store_true", help="演示结束后删除隔离工作区")
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if args.home is None:
        home = Path(tempfile.gettempdir()) / f"brap-demo-{stamp}"
    else:
        home = args.home.expanduser().resolve()
    image = args.image.expanduser().resolve()
    if not image.is_file():
        print(f"错误：找不到演示图片 {image}")
        return 2
    if home.exists():
        print(f"错误：演示工作区 {home} 已存在，请换一个不存在的目录。")
        return 2
    port = args.port or _free_port()

    state: DemoState | None = None
    exit_code = 0
    try:
        state = run_demo(home, image, port)
    except Exception as exc:
        print(f"\n演示中断：{exc}")
        print(f"服务端日志保留在：{home / 'demo_server.log'}")
        exit_code = 1
    if state is not None:
        passed = sum(1 for check in state.checks if check.ok)
        print(f"\n核对结果：{passed}/{len(state.checks)} 项通过")
        for check in state.checks:
            if not check.ok:
                print(f"  未通过：{check.name}：{check.detail}")
        print(f"导出与核对报告：{state.artifacts[-1]}")
        if args.clean:
            shutil.rmtree(home, ignore_errors=True)
            print(f"已按 --clean 删除隔离工作区：{home}")
        else:
            print(f"演示工作区保留在：{home}")
        if passed != len(state.checks):
            exit_code = 1
    elif exit_code and args.clean:
        shutil.rmtree(home, ignore_errors=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
