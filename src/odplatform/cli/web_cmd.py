"""``odp web``：初始化 Web 业务数据并启动 FastAPI 后端服务。"""

from __future__ import annotations

import click


@click.group(help="Web 后端服务：初始化账号、模型与数据库，并启动 HTTP API。")
def web_group() -> None:
    """Web 相关子命令。"""


@web_group.command("serve")
@click.option("--host", default="127.0.0.1", show_default=True, help="监听地址。")
@click.option(
    "--port",
    default=8000,
    show_default=True,
    type=click.IntRange(1, 65535),
    help="监听端口。",
)
def serve_cmd(host: str, port: int) -> None:
    """初始化 Web 数据库、生成首次示例记录并启动后端，默认只监听本机。"""
    import uvicorn

    from odplatform.web import db, model_info, recognition
    from odplatform.web.app import create_app

    init = db.initialize_database()
    click.echo(f"Web 数据库：{init.database_path}")
    if init.admin_created:
        click.echo("已创建默认管理员账号（仅本次显示初始密码，请登录后立即修改）：")
        click.echo(f"  用户名：{init.admin_username}")
        click.echo(f"  初始密码：{init.admin_password}")
    else:
        click.echo("默认管理员已存在，未重置密码。")
    example_created = 0
    try:
        example_created = recognition.ensure_examples()
    except Exception as exc:  # 示例失败不影响服务启动
        click.echo(f"提示：首次示例记录生成失败（{exc}），不影响上传识别。")
    if example_created:
        click.echo(f"已生成 {example_created} 条示例识别记录（内置演示盲文图）。")
    try:
        info = model_info.model_info()
        model_dir = info.get("model_dir") or "未知"
        settings = info.get("settings") or {}
        threshold = settings.get("conf_threshold")
        state = "已就绪" if info.get("model_ready") else "未就绪"
        click.echo(f"生产模型：{model_dir}（{state}）；当前凸点置信度阈值：{threshold}")
    except Exception as exc:  # 服务仍可启动，界面会在模型接口返回 503
        click.echo(f"提示：模型尚未就绪（{exc}），上传识别接口会返回服务不可用。")
    click.echo(f"接口文档：http://{host}:{port}/docs")
    click.echo(f"健康检查：http://{host}:{port}/api/health")
    uvicorn.run(create_app(), host=host, port=port)
