# ruff: noqa: T201 - 独立演示脚本，按用途直接向终端输出进度

"""阶段六可重复演示脚本：在隔离工作区里启动真实服务并跑通完整业务流程。

脚本只通过公开 HTTP 接口操作，使用真实 ONNX 模型和真实盲文图片，依次完成：
登录与首次改密 → 创建教材和学生 → 上传识别 → 人工校对 → 独立重新识别
→ 建作业 → 批改与错点 → 导出 TXT/Word/标注图 → 统计与统计导出 → 核对落盘产物。

默认在工作区之外的临时目录新建演示工作区（不触碰真实 ``ODP_HOME``），
结束后保留工作区和报告；加 ``--clean`` 可在服务停止后删除该演示工作区。

用法：
    uv run python scripts/demo.py
    uv run python scripts/demo.py --home D:\\demo\\stage6 --port 8765
    uv run python scripts/demo.py --skip-rerun --clean

依赖：当前仓库已通过 ``uv sync`` 安装环境、已内置前端 ``apps/web/dist``、
``models/dsbi/braille-yolo`` 生产模型，以及 ``data/raw/dsbi`` 中的 DSBI 原图。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
DEFAULT_IMAGE = REPO / "data" / "raw" / "dsbi" / "Massage" / "M+5+recto.jpg"
MODEL_REL = Path("dsbi") / "braille-yolo"
INITIAL_USERNAME = "demo_admin"
INITIAL_PASSWORD = "DemoPass!2026"
NEW_PASSWORD = "DemoPass!2027"
DEMO_STUDENT = {
    "name": "演示学生",
    "class_name": "盲文2401班",
    "student_no": "DEMO001",
    "note": "阶段六演示数据（脚本自动创建）",
}
DEMO_TEXTBOOK = {
    "title": "阶段六演示课文",
    "description": "用于演示的短课文，与识别的按摩教材页无对应关系",
    "source": "阶段六演示脚本自编",
    "content": "盲文识别与转写",
    "is_active": True,
}
DEMO_ASSIGNMENT_TITLE = "阶段六演示作业"
DEMO_PAGE_TITLE = "阶段六演示页"
DEMO_SCORE = 92.5
DEMO_GRADE = "优秀"
DEMO_PROOFREAD_LINE = "盲文识别与转写演示"


@dataclass
class Check:
    """一条演示核对结果。"""

    name: str
    detail: str
    ok: bool = True


@dataclass
class DemoState:
    """演示过程中收集的结果，用于生成报告。"""

    checks: list[Check] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    artifacts: list[dict[str, Any]] = field(default_factory=list)

    def check(self, name: str, condition: bool, detail: str) -> None:
        """记录一条核对项；失败项会在最终结果中导致非零退出码。"""
        self.checks.append(Check(name=name, detail=detail, ok=bool(condition)))
        mark = "通过" if condition else "失败"
        print(f"  [{mark}] {name}：{detail}")

    @property
    def passed(self) -> int:
        return sum(1 for item in self.checks if item.ok)

    @property
    def failed(self) -> list[Check]:
        return [item for item in self.checks if not item.ok]


class ApiError(RuntimeError):
    """HTTP 请求失败时携带状态码与服务端说明。"""

    def __init__(self, status: int, body: str, method: str, path: str) -> None:
        super().__init__(f"{method} {path} -> HTTP {status}: {body}")
        self.status = status
        self.body = body
        self.method = method
        self.path = path


class ApiClient:
    """仅用标准库实现的 JSON/二进制 HTTP 客户端。"""

    def __init__(self, base_url: str, timeout: float = 180.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def request(
        self,
        method: str,
        path: str,
        *,
        payload: Any | None = None,
        token: str | None = None,
        raw: bool = False,
        headers: dict[str, str] | None = None,
    ) -> Any:
        """发请求；非 2xx 时抛出带服务端说明的 ApiError。"""
        request_headers = dict(headers or {})
        data: bytes | None = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        if token:
            request_headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            self.base_url + path, data=data, headers=request_headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read()
                if raw:
                    return body, response.headers.get("Content-Type", "")
                if not body:
                    return {}
                return json.loads(body.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body_text = exc.read().decode("utf-8", errors="replace")
            raise ApiError(exc.code, body_text, method, path) from exc

    def get(self, path: str, *, token: str | None = None, raw: bool = False) -> Any:
        return self.request("GET", path, token=token, raw=raw)

    def post(
        self,
        path: str,
        payload: Any | None = None,
        *,
        token: str | None = None,
        raw: bool = False,
    ) -> Any:
        return self.request("POST", path, payload=payload, token=token, raw=raw)

    def patch(self, path: str, payload: Any, *, token: str | None = None) -> Any:
        return self.request("PATCH", path, payload=payload, token=token)

    def put(self, path: str, payload: Any, *, token: str | None = None) -> Any:
        return self.request("PUT", path, payload=payload, token=token)


def sha256_file(path: Path) -> str:
    """计算文件 SHA-256。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    """计算内存内容 SHA-256。"""
    return hashlib.sha256(data).hexdigest()


def make_home(base: Path | None) -> Path:
    """创建全新的演示工作区目录，避免覆盖任何已有内容。"""
    if base is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".") / (
            f"odp-stage6-demo-{stamp}"
        )
    base = base.resolve()
    if base.exists() and any(base.iterdir()):
        raise SystemExit(f"演示工作区目录必须为空或不存在，避免覆盖已有文件：{base}")
    base.mkdir(parents=True, exist_ok=True)
    return base


def find_odp() -> list[str]:
    """返回启动 ``odp`` 的命令前缀。"""
    candidates = [
        REPO / ".venv" / "Scripts" / "odp.exe",
        REPO / ".venv" / "Scripts" / "odp",
        REPO / ".venv" / "bin" / "odp",
    ]
    for candidate in candidates:
        if candidate.exists():
            return [str(candidate)]
    found = shutil.which("odp")
    if found:
        return [found]
    raise SystemExit("找不到 odp 命令；请先在仓库根目录执行 uv sync。")


def init_demo_workspace(home: Path, image: Path) -> None:
    """用 odp init 初始化隔离工作区，并复制生产模型与模型配置。"""
    if not image.is_file():
        raise SystemExit(
            f"找不到演示图片：{image}\n"
            "请确认 data/raw/dsbi 存在，或用 --image 指定一张真实盲文图片。"
        )
    model_src = REPO / "models" / MODEL_REL
    config_src = REPO / "configs" / "models.yaml"
    dist_src = REPO / "apps" / "web" / "dist"
    if not (model_src / "model.onnx").is_file():
        raise SystemExit(f"找不到生产模型：{model_src}（至少需要 model.onnx 与模型卡）")
    if not config_src.is_file():
        raise SystemExit(f"找不到模型配置：{config_src}")
    if not (dist_src / "index.html").is_file():
        raise SystemExit(
            f"找不到已构建的前端：{dist_src / 'index.html'}\n"
            "请先在仓库根目录执行 `cd apps/web && npm install && npm run build`。"
        )
    print(f"[1/7] 初始化隔离工作区：{home}")
    subprocess.run([*find_odp(), "init", str(home)], check=True, cwd=str(REPO))
    # 复制模型归档与模型配置；模型只在隔离工作区读取，不会修改仓库中的生产模型。
    target_model = home / "models" / MODEL_REL
    target_model.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(model_src, target_model)
    shutil.copy2(config_src, home / "configs" / "models.yaml")
    # `odp web serve` 按工作区查找 apps/web/dist，隔离工作区同样需要这份已构建前端。
    target_dist = home / "apps" / "web" / "dist"
    target_dist.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(dist_src, target_dist)


def pick_port(preferred: int) -> int:
    """检查端口是否空闲。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sock.connect_ex(("127.0.0.1", preferred)) == 0:
            raise SystemExit(f"端口 {preferred} 已被占用，请用 --port 指定空闲端口。")
    return preferred


def start_server(home: Path, port: int, log_path: Path) -> tuple[subprocess.Popen[str], Any]:
    """在隔离工作区启动 odp web serve，等待健康检查通过。"""
    env = os.environ.copy()
    env["ODP_HOME"] = str(home)
    env["ODP_ADMIN_USERNAME"] = INITIAL_USERNAME
    env["ODP_ADMIN_PASSWORD"] = INITIAL_PASSWORD
    env["PYTHONUTF8"] = "1"
    env.pop("ODP_TOKEN_SECRET", None)
    log_handle = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [*find_odp(), "web", "serve", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(REPO),
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        text=True,
    )
    client = ApiClient(f"http://127.0.0.1:{port}")
    deadline = time.monotonic() + 90.0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            log_handle.close()
            raise SystemExit(
                f"服务启动失败，退出码 {process.returncode}。服务日志：\n"
                + log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
            )
        try:
            health = client.get("/api/health")
            if health.get("status") == "ok":
                return process, log_handle
        except Exception:
            time.sleep(0.4)
    process.terminate()
    log_handle.close()
    raise SystemExit(f"等待服务健康检查超时（90 秒）。服务日志：{log_path}")


def stop_server(process: subprocess.Popen[str], log_handle: Any) -> None:
    """停止演示服务并关闭日志。"""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
    log_handle.close()


def upload_image(
    client: ApiClient,
    token: str,
    image: Path,
    *,
    title: str,
    student_id: int,
    textbook_id: int,
) -> dict[str, Any]:
    """用 multipart 上传真实图片并等待识别结果。"""
    boundary = "----odp-demo-" + uuid.uuid4().hex
    content_type = "image/jpeg" if image.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    parts: list[bytes] = []

    def add_field(name: str, value: str) -> None:
        parts.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
            ).encode()
        )

    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{image.name}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        + image.read_bytes()
        + b"\r\n"
    )
    add_field("title", title)
    add_field("student_id", str(student_id))
    add_field("use_textbook", "true")
    add_field("textbook_id", str(textbook_id))
    parts.append(f"--{boundary}--\r\n".encode())
    body = b"".join(parts)
    request = urllib.request.Request(
        client.base_url + "/api/recognitions",
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise ApiError(exc.code, detail, "POST", "/api/recognitions") from exc


def download(
    client: ApiClient, token: str, path: str, destination: Path, state: DemoState
) -> bytes:
    """下载受鉴权保护的文件并核对非空、记录哈希。"""
    data, content_type = client.get(path, token=token, raw=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    state.artifacts.append(
        {
            "path": str(destination),
            "bytes": len(data),
            "content_type": content_type,
            "sha256": sha256_bytes(data),
        }
    )
    return data


def count_boxes(recognition: dict[str, Any]) -> int:
    """统计识别结果全部行的盲符框数量。"""
    return sum(len(line.get("boxes") or []) for line in recognition.get("lines") or [])


def run_demo(args: argparse.Namespace) -> int:
    """执行完整演示并生成 Markdown/JSON 报告。"""
    home = make_home(Path(args.home).expanduser() if args.home else None)
    image = Path(args.image).expanduser().resolve() if args.image else DEFAULT_IMAGE
    port = pick_port(args.port)
    state = DemoState()
    state.facts.update(
        {
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "home": str(home),
            "port": port,
            "image": str(image),
            "image_sha256": sha256_file(image) if image.is_file() else None,
            "image_bytes": image.stat().st_size if image.is_file() else None,
            "python": sys.version.split()[0],
        }
    )
    init_demo_workspace(home, image)
    log_path = home / "server.log"
    process: subprocess.Popen[str] | None = None
    log_handle: Any = None
    finished_ok = False
    try:
        print(f"[2/7] 启动真实服务：http://127.0.0.1:{port}（隔离工作区 {home}）")
        process, log_handle = start_server(home, port, log_path)
        client = ApiClient(f"http://127.0.0.1:{port}")

        # ---- 登录与改密 ----
        print("[3/7] 登录、首次改密并核对鉴权")
        initial = client.post(
            "/api/auth/login",
            {"username": INITIAL_USERNAME, "password": INITIAL_PASSWORD},
        )
        initial_token = initial["access_token"]
        state.check(
            "首次登录要求改密",
            bool(initial.get("user", {}).get("must_change_password")),
            f"user={initial.get('user', {}).get('username')} role={initial.get('user', {}).get('role')} "
            f"must_change_password={initial.get('user', {}).get('must_change_password')}",
        )
        changed = client.post(
            "/api/auth/change-password",
            {"old_password": INITIAL_PASSWORD, "new_password": NEW_PASSWORD},
            token=initial_token,
        )
        token = changed["access_token"]
        old_token_status = 0
        try:
            client.get("/api/auth/me", token=initial_token)
        except ApiError as exc:
            old_token_status = exc.status
        state.check(
            "改密后旧令牌失效", old_token_status == 401, f"旧令牌请求返回 HTTP {old_token_status}"
        )
        me = client.get("/api/auth/me", token=token)
        state.check(
            "新令牌可访问当前用户",
            me.get("user", {}).get("must_change_password") is False,
            "当前用户需改密标记为 false",
        )

        # ---- 基础资料 ----
        print("[4/7] 创建教材、学生并核对模型与参考表")
        textbook = client.post("/api/textbooks", DEMO_TEXTBOOK, token=token)
        textbook_id = int(textbook["id"])
        student = client.post("/api/students", DEMO_STUDENT, token=token)
        student_id = int(student["id"])
        state.check(
            "教材与学生已创建",
            textbook.get("is_builtin") is False and student.get("student_no") == "DEMO001",
            f"textbook_id={textbook_id} student_id={student_id} textbook_source={textbook.get('source')}",
        )
        system = client.get("/api/system/model", token=token)
        model_name = system.get("model")
        threshold = system.get("threshold", {}).get("effective")
        state.check(
            "生产模型与阈值可用",
            model_name == "braille-yolo" and threshold == 0.15,
            f"model={model_name} effective_threshold={threshold}",
        )
        reference = client.get("/api/textbooks/reference", token=token)
        reference_total = int(reference.get("total", 0))
        state.check("63 条盲文对照表已加载", reference_total >= 63, f"total={reference_total}")
        front_html, _ = client.get("/", raw=True)
        front_text = front_html.decode("utf-8", errors="replace")
        asset_match = re.search(r'/assets/index-[^"\\]+', front_text)
        asset_ok = bool(asset_match)
        if asset_match:
            asset_body, asset_type = client.get(asset_match.group(0), raw=True)
            asset_ok = len(asset_body) > 0 and "javascript" in asset_type
            front_asset = {
                "path": asset_match.group(0),
                "bytes": len(asset_body),
                "content_type": asset_type,
            }
        else:
            front_asset = None
        state.check(
            "已构建前端由同一服务提供",
            'id="app"' in front_text and asset_ok,
            f"index_asset={front_asset}",
        )

        # ---- 上传识别 ----
        print("[5/7] 上传真实盲文图片并执行完整识别")
        recognition = upload_image(
            client,
            token,
            image,
            title=DEMO_PAGE_TITLE,
            student_id=student_id,
            textbook_id=textbook_id,
        )
        rec_id = int(recognition["id"])
        lines = recognition.get("lines") or []
        box_count = count_boxes(recognition)
        summary = recognition.get("summary") or {}
        quality = recognition.get("quality") or {}
        first_original = lines[0]["text"] if lines else ""
        state.facts.update(
            {
                "recognition_id": rec_id,
                "original_filename": recognition.get("original_filename"),
                "quality": quality,
                "line_count": int(summary.get("line_count", 0)),
                "suspicious_lines": int(summary.get("suspicious_lines", 0)),
                "suspicious_tokens": int(summary.get("suspicious_tokens", 0)),
                "box_count": box_count,
                "first_line_original": first_original,
                "recognition_runs": recognition.get("runs"),
            }
        )
        state.check(
            "真实模型识别完成",
            recognition.get("status") == "completed" and len(lines) > 0 and box_count > 0,
            f"recognition_id={rec_id} status={recognition.get('status')} lines={len(lines)} boxes={box_count} "
            f"line_count={summary.get('line_count')}",
        )
        state.check(
            "质量预检通过并保存运行链",
            quality.get("ok") is True
            and all(
                (recognition.get("runs") or {}).get(key)
                for key in ("preprocess", "infer", "transcribe", "proofread")
            ),
            f"contrast={quality.get('contrast')} blur={quality.get('blur_score')} runs={recognition.get('runs')}",
        )
        print(f"      原始第 1 行（模型未校对）：{first_original}")
        print(
            f"      全页：{len(lines)} 行、{box_count} 个盲符框、"
            f"可疑行 {summary.get('suspicious_lines')}、可疑标记 {summary.get('suspicious_tokens')}"
        )

        # ---- 人工校对 ----
        print("[6/7] 人工校对、独立重识别、建作业、批改、导出与统计")
        edited_lines = [
            {"line": int(item["line"]), "text": DEMO_PROOFREAD_LINE if index == 0 else item["text"]}
            for index, item in enumerate(lines)
        ]
        updated = client.patch(
            f"/api/recognitions/{rec_id}",
            {
                "lines": edited_lines,
                "note": "阶段六演示：人工校对第 1 行并标记已校对",
                "mark_reviewed": True,
            },
            token=token,
        )
        reviewed_run = (updated.get("runs") or {}).get("reviewed")
        state.check(
            "人工校对已保存并生成 reviewed 运行",
            updated.get("review_status") == "reviewed" and bool(reviewed_run),
            f"review_status={updated.get('review_status')} changed_lines="
            f"{(updated.get('summary') or {}).get('changed_lines')} reviewed_run={reviewed_run}",
        )
        state.facts["reviewed_run"] = reviewed_run
        state.facts["proofread_line"] = DEMO_PROOFREAD_LINE

        rerun_id: int | None = None
        if not args.skip_rerun:
            rerun = client.post(
                f"/api/recognitions/{rec_id}/rerun",
                {"threshold": 0.25, "use_textbook": True, "textbook_id": textbook_id},
                token=token,
            )
            rerun_id = int(rerun["id"])
            state.facts.update(
                {
                    "rerun_id": rerun_id,
                    "rerun_threshold": rerun.get("threshold"),
                    "rerun_line_count": (rerun.get("summary") or {}).get("line_count"),
                    "rerun_box_count": count_boxes(rerun),
                }
            )
            state.check(
                "重新识别生成独立记录",
                rerun_id != rec_id
                and rerun.get("status") == "completed"
                and rerun.get("threshold") == 0.25,
                f"rerun_id={rerun_id} status={rerun.get('status')} threshold={rerun.get('threshold')} "
                f"lines={(rerun.get('summary') or {}).get('line_count')} boxes={count_boxes(rerun)}",
            )

        assignment = client.post(
            "/api/assignments",
            {
                "title": DEMO_ASSIGNMENT_TITLE,
                "student_id": student_id,
                "assigned_date": datetime.now().date().isoformat(),
                "due_date": (datetime.now().date() + timedelta(days=7)).isoformat(),
                "note": "阶段六演示：盲文页识别、校对与批改",
                "recognition_ids": [rec_id],
            },
            token=token,
        )
        assignment_id = int(assignment["id"])
        a_summary = assignment.get("summary") or {}
        state.check(
            "作业已创建并引用已校对页面",
            a_summary.get("page_count") == 1 and a_summary.get("reviewed_pages") == 1,
            f"assignment_id={assignment_id} page_count={a_summary.get('page_count')} "
            f"reviewed_pages={a_summary.get('reviewed_pages')}",
        )
        state.facts.update(
            {
                "assignment_id": assignment_id,
                "assignment_dates": {
                    "assigned_date": assignment.get("assigned_date"),
                    "due_date": assignment.get("due_date"),
                },
            }
        )

        graded = client.patch(
            f"/api/assignments/{assignment_id}/grading",
            {
                "grade": DEMO_GRADE,
                "score": DEMO_SCORE,
                "comment": "转写基本完整，注意首行误识。",
                "grading_status": "graded",
            },
            token=token,
        )
        grading = graded.get("grading") or {}
        state.check(
            "批改已保存",
            grading.get("grading_status") == "graded"
            and grading.get("score") == DEMO_SCORE
            and grading.get("grade") == DEMO_GRADE,
            f"grading_status={grading.get('grading_status')} grade={grading.get('grade')} "
            f"score={grading.get('score')} comment={grading.get('comment')}",
        )
        actual_char = (first_original or "成")[0]
        error = client.post(
            f"/api/assignments/{assignment_id}/errors",
            {
                "error_type": "wrong_char",
                "recognition_id": rec_id,
                "line_no": 1,
                "expected": "盲",
                "actual": actual_char,
                "note": "演示错点：模型首行首字误识，人工已在校对稿中修正",
            },
            token=token,
        )
        state.check(
            "错点已登记并挂到对应页面",
            error.get("assignment_id") == assignment_id
            and error.get("recognition_id") == rec_id
            and error.get("line_no") == 1
            and error.get("error_type") == "wrong_char",
            f"error_id={error.get('id')} type={error.get('error_type')} label={error.get('error_label')} "
            f"line={error.get('line_no')} expected={error.get('expected')} actual={error.get('actual')}",
        )
        state.facts["error_id"] = error.get("id")

        export = client.post(
            f"/api/assignments/{assignment_id}/export",
            {"formats": ["txt", "docx", "images"]},
            token=token,
        )
        downloads = home / "demo-downloads"
        exported: dict[str, dict[str, Any]] = {}
        for item in export.get("files") or []:
            fmt = item.get("format")
            filename = Path(item.get("filename", f"export.{fmt}")).name
            target = downloads / filename
            data = download(client, token, item["download_url"], target, state)
            exported[str(fmt)] = {
                "filename": filename,
                "path": str(target),
                "bytes": len(data),
                "download_url": item["download_url"],
                "sha256": sha256_bytes(data),
            }
        formats = set(exported)
        state.check(
            "作业导出 TXT/Word/标注图三种格式",
            formats == {"txt", "docx", "images"},
            f"formats={sorted(formats)} files={[item['filename'] for item in exported.values()]}",
        )
        txt_body = (
            Path(exported["txt"]["path"]).read_text(encoding="utf-8") if "txt" in exported else ""
        )
        docx_ok = False
        docx_xml = ""
        if "docx" in exported:
            docx_ok = Path(exported["docx"]["path"]).read_bytes()[:2] == b"PK"
            try:
                with zipfile.ZipFile(exported["docx"]["path"]) as archive:
                    docx_xml = archive.read("word/document.xml").decode("utf-8", errors="replace")
                docx_ok = docx_ok and DEMO_STUDENT["name"] in docx_xml and DEMO_GRADE in docx_xml
            except (KeyError, zipfile.BadZipFile):
                docx_ok = False
        state.check(
            "导出文件内容可读且相互一致",
            DEMO_STUDENT["name"] in txt_body
            and DEMO_STUDENT["class_name"] in txt_body
            and DEMO_ASSIGNMENT_TITLE in txt_body
            and "92.5" in txt_body
            and DEMO_GRADE in txt_body
            and DEMO_PROOFREAD_LINE in txt_body
            and "盲" in txt_body
            and docx_ok,
            f"txt_bytes={exported.get('txt', {}).get('bytes')} docx_bytes={exported.get('docx', {}).get('bytes')} "
            f"zip_bytes={exported.get('images', {}).get('bytes')}",
        )
        images_zip_ok = False
        if "images" in exported:
            try:
                with zipfile.ZipFile(exported["images"]["path"]) as archive:
                    names = archive.namelist()
                images_zip_ok = any(
                    name.lower().endswith((".jpg", ".jpeg", ".png")) for name in names
                )
            except zipfile.BadZipFile:
                images_zip_ok = False
        state.check(
            "标注图 ZIP 含图片文件",
            images_zip_ok,
            f"entries={names if images_zip_ok else '无法读取'}",
        )
        state.facts["export_files"] = exported

        stats = client.get("/api/statistics", token=token)
        stats_summary = stats.get("summary") or {}
        state.check(
            "统计与批改结果一致",
            stats_summary.get("assignment_count") == 1
            and stats_summary.get("graded_count") == 1
            and stats_summary.get("average_score") == DEMO_SCORE
            and stats_summary.get("error_count") == 1
            and stats_summary.get("student_errors") == 1,
            f"assignments={stats_summary.get('assignment_count')} graded={stats_summary.get('graded_count')} "
            f"average={stats_summary.get('average_score')} errors={stats_summary.get('error_count')} "
            f"student_errors={stats_summary.get('student_errors')}",
        )
        state.facts["statistics"] = stats_summary

        stats_export = client.post("/api/statistics/export", {"format": "txt"}, token=token)
        stats_file = (stats_export.get("files") or [{}])[0]
        stats_data = download(
            client,
            token,
            stats_file.get("download_url", ""),
            downloads / Path(stats_file.get("filename", "statistics.txt")).name,
            state,
        )
        stats_txt = stats_data.decode("utf-8", errors="replace")
        state.check(
            "统计报告可导出并包含平均分与班级",
            "92.5" in stats_txt and DEMO_STUDENT["class_name"] in stats_txt,
            f"filename={stats_file.get('filename')} bytes={len(stats_data)}",
        )

        media_summary: dict[str, int] = {}
        for kind in ("original", "annotated", "enhanced", "binary"):
            media, media_type = client.get(
                f"/api/recognitions/{rec_id}/media/{kind}", token=token, raw=True
            )
            media_summary[kind] = len(media)
            if kind in {"original", "annotated"}:
                download(
                    client,
                    token,
                    f"/api/recognitions/{rec_id}/media/{kind}",
                    downloads
                    / f"demo-{kind}{'.jpg' if image.suffix.lower() in {'.jpg', '.jpeg'} else '.png'}",
                    state,
                )
            state.check(
                f"识别媒体 {kind} 可读取",
                len(media) > 0 and media_type.startswith("image/"),
                f"bytes={len(media)} content_type={media_type}",
            )
        state.facts["media_bytes"] = media_summary

        rec_list = client.get("/api/recognitions", token=token)
        expected_total = 1 if args.skip_rerun else 2
        state.check(
            "识别列表记录数正确",
            rec_list.get("total") == expected_total,
            f"total={rec_list.get('total')} expected={expected_total}",
        )

        print("[7/7] 生成演示报告与 JSON 摘要")
        report_path = home / "demo-report.md"
        summary_path = home / "demo-summary.json"
        finished_at = datetime.now(UTC).isoformat(timespec="seconds")
        state.facts["finished_at"] = finished_at
        state.facts["checks_total"] = len(state.checks)
        state.facts["checks_passed"] = state.passed
        state.facts["checks_failed"] = [item.name for item in state.failed]
        state.facts["artifacts"] = state.artifacts
        report = render_report(state, image, home, port, args.skip_rerun)
        report_path.write_text(report, encoding="utf-8")
        summary_path.write_text(
            json.dumps(
                {"facts": state.facts, "checks": [item.__dict__ for item in state.checks]},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        state.artifacts.extend(
            [
                {
                    "path": str(report_path),
                    "bytes": report_path.stat().st_size,
                    "sha256": sha256_file(report_path),
                },
                {
                    "path": str(summary_path),
                    "bytes": summary_path.stat().st_size,
                    "sha256": sha256_file(summary_path),
                },
            ]
        )

        print("")
        print(f"演示结果：{state.passed}/{len(state.checks)} 项通过，{len(state.failed)} 项失败")
        print(f"演示工作区：{home}")
        print(f"演示报告：{report_path}")
        print(f"服务日志：{log_path}")
        print(f"下载产物：{downloads}")
        if state.failed:
            for item in state.failed:
                print(f"  失败项：{item.name} — {item.detail}")
            return 1
        finished_ok = True
        print("全部核对通过。")
        print("如需在浏览器查看同一套演示数据，可另开终端执行：")
        print(f'  $env:ODP_HOME="{home}"; uv run odp web serve --port {port}')
        print(f"  然后打开 http://127.0.0.1:{port}/ ，账号 {INITIAL_USERNAME}，密码 {NEW_PASSWORD}")
        return 0
    finally:
        if process is not None:
            stop_server(process, log_handle)
        if args.clean and finished_ok:
            shutil.rmtree(home, ignore_errors=True)
            print(f"已按 --clean 清理演示工作区：{home}")


def render_report(state: DemoState, image: Path, home: Path, port: int, skip_rerun: bool) -> str:
    """把本次真实运行结果渲染为 Markdown 报告。"""
    facts = state.facts
    lines = [
        "# 阶段六演示运行记录",
        "",
        f"- 生成时间（UTC）：{facts.get('finished_at')}",
        f"- 演示结果：**{state.passed}/{len(state.checks)} 项通过，{len(state.failed)} 项失败**",
        f"- 演示工作区：`{home}`",
        f"- 本地地址：`http://127.0.0.1:{port}`（演示结束后已停止服务）",
        f"- 演示图片：`{image}`",
        f"- 图片 SHA-256：`{facts.get('image_sha256')}`",
        f"- 运行环境：Python {facts.get('python')}、FastAPI/uvicorn、真实 ONNX 模型 `models/dsbi/braille-yolo`",
        "",
        "## 演示步骤与核对结果",
        "",
        "| 序号 | 核对项 | 实际结果 | 状态 |",
        "| --- | --- | --- | --- |",
    ]
    for index, item in enumerate(state.checks, 1):
        detail = item.detail.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {index} | {item.name} | {detail} | {'通过' if item.ok else '失败'} |")
    lines.extend(
        [
            "",
            "## 本次识别的真实输出与人工校对",
            "",
            f"- 识别记录 ID：`{facts.get('recognition_id')}`；原始文件名：`{facts.get('original_filename')}`；"
            f"质量指标：对比度 {facts.get('quality', {}).get('contrast')}、清晰度 {facts.get('quality', {}).get('blur_score')}、"
            f"极性 {facts.get('quality', {}).get('polarity')}。",
            f"- 模型检测并转写：**{facts.get('line_count')} 行、{facts.get('box_count')} 个盲符框**，"
            f"其中可疑行 {facts.get('suspicious_lines')} 行、可疑标记 {facts.get('suspicious_tokens')} 个。",
            f"- 模型未校对的第 1 行原文：`{facts.get('first_line_original')}`。",
            f"- 人工校对后第 1 行：`{facts.get('proofread_line')}`（整行改写为演示文本；其余行保持原输出）。",
            f"- 校对生成的运行：`{facts.get('reviewed_run')}`。",
            f"- 识别运行链：`{json.dumps(facts.get('recognition_runs'), ensure_ascii=False)}`。",
        ]
    )
    if not skip_rerun:
        lines.append(
            f"- 独立重新识别（阈值 0.25）：记录 ID `{facts.get('rerun_id')}`，"
            f"阈值 `{facts.get('rerun_threshold')}`，{facts.get('rerun_line_count')} 行、"
            f"{facts.get('rerun_box_count')} 个盲符框；该记录未加入作业，不影响统计。"
        )
    lines.extend(
        [
            "",
            "## 演示数据",
            "",
            "| 项目 | 值 |",
            "| --- | --- |",
            f"| 管理员 | `{INITIAL_USERNAME}` / 初始 `{INITIAL_PASSWORD}` → 演示后 `{NEW_PASSWORD}` |",
            f"| 学生 | {DEMO_STUDENT['name']}（{DEMO_STUDENT['class_name']}，学号 {DEMO_STUDENT['student_no']}） |",
            f"| 教材 | {DEMO_TEXTBOOK['title']}（来源：{DEMO_TEXTBOOK['source']}） |",
            f"| 作业 | {DEMO_ASSIGNMENT_TITLE}，{facts.get('assignment_dates')} |",
            f"| 批改 | {DEMO_GRADE} / {DEMO_SCORE} 分 / 已批改 |",
            f"| 统计 | {json.dumps(facts.get('statistics'), ensure_ascii=False)} |",
            "",
            "## 下载与落盘产物",
            "",
            "| 产物 | 大小（字节） | SHA-256 | 路径 |",
            "| --- | ---: | --- | --- |",
        ]
    )
    for artifact in state.artifacts:
        size = artifact.get("bytes", "")
        digest = artifact.get("sha256") or ""
        path = artifact.get("path", "")
        lines.append(f"| {Path(path).name} | {size} | `{digest}` | `{path}` |")
    lines.extend(
        [
            "",
            "## 脚本自动核对的边界与如实说明",
            "",
            "- 本脚本走真实 HTTP 接口、真实 SQLite 数据库、真实文件读写、真实模型推理；前端构建产物也由同一服务通过 HTTP 校验可访问。浏览器界面的人工点击验收见阶段五 E2E 记录，不由本脚本替代。",
            "- 图片质量预检是真实门槛：`FM+14.jpg` 等低对比度原图会被 422 拒绝；演示选用能通过预检的 DSBI 原图 `Massage/M+5+recto.jpg`。",
            "- 模型原始转写存在明显误识与可疑标记（见上）；演示将第 1 行人工改写为 `盲文识别与转写演示`，**不把改写后的文本当作模型准确率**。脚本没有计算字符准确率，页面其余行保留模型原始输出。",
            "- 演示教材为脚本自编短课文，只用于演示教材创建与关联，不代表模型在该教材上有精度提升。",
            "- 重新识别会新建一条独立记录；作业只引用人工校对后的原记录，因此统计只含 1 页、1 条学生错点。",
            "- 演示隔离在临时工作区，不读写真实 `var/` 数据库；模型为复制到临时工作区的同一生产模型。",
            "",
            "## 复现命令",
            "",
            "```powershell",
            "cd D:\\TRANG\\ODPlatform",
            "uv run python scripts/demo.py",
            "```",
            "",
            "工作区根目录的 `scripts/demo.py` 每次会新建隔离工作区（`--home` 可指定空目录，`--port` 可改端口，`--skip-rerun` 可跳过独立重识别，`--clean` 可在通过后删除临时工作区）。",
            "",
        ]
    )
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(
        description="阶段六可重复演示：启动隔离 ODPlatform 服务，通过真实 HTTP 接口走通识别→校对→作业→批改→统计→导出全流程。"
    )
    parser.add_argument(
        "--home", default=None, help="演示工作区目录（必须不存在或为空；默认在系统临时目录新建）"
    )
    parser.add_argument("--port", type=int, default=8765, help="演示服务端口（默认 8765）")
    parser.add_argument(
        "--image",
        default=None,
        help="要上传的真实盲文图片（默认 data/raw/dsbi/Massage/M+5+recto.jpg）",
    )
    parser.add_argument("--skip-rerun", action="store_true", help="跳过独立重新识别，缩短演示时间")
    parser.add_argument(
        "--clean", action="store_true", help="全部核对通过后删除演示工作区（失败时保留便于排查）"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """脚本入口。"""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    try:
        return run_demo(args)
    except KeyboardInterrupt:
        print("\n演示被手动中断。", file=sys.stderr)
        return 130
    except (ApiError, SystemExit) as exc:
        print(f"\n演示失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
