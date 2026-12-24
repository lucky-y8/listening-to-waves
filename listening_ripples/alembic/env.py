from logging.config import fileConfig
import asyncio
import json
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from alembic import context

# 导入你的配置和模型
import sys
from pathlib import Path

# 添加项目路径到 sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from listening_ripples.config import settings
from listening_ripples.extensions.db_extension import Base

# 导入所有模型（确保 Alembic 能检测到）
from listening_ripples.models.users import User
from listening_ripples.models.registration import RegistrationChallenge
from listening_ripples.models.monitoring import Monitor, Mention, Alert
from listening_ripples.business import models as business_models

# Alembic Config 对象
config = context.config

# 设置数据库连接 URL
config.set_main_option('sqlalchemy.url', settings.SQLALCHEMY_DATABASE_URI.replace("%", "%%"))

# 解释 Python 日志配置文件
if config.config_file_name is not None and "connection" not in config.attributes:
    fileConfig(config.config_file_name)

# 设置 target_metadata 为你的 Base.metadata
target_metadata = Base.metadata

# 其他值从 Alembic 配置中获取


def run_migrations_offline() -> None:
    """
    离线模式：生成 SQL 脚本而不连接数据库
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def compare_schedule_defaults(ctx, inspected, column, current, default, rendered):
    # PostgreSQL lacks an equality operator for json. Compare the two schedule
    # arrays as JSON literals and leave all other comparisons to Alembic.
    if (ctx.dialect.name != "postgresql" or column.table.name != "push_channel"
            or column.name not in {"risk_levels", "weekdays"}):
        return None
    if current is None or rendered is None:
        return current != rendered
    try:
        return json.loads(current.removesuffix("::json").strip("'")) != json.loads(rendered.strip("'"))
    except ValueError:
        return True


def do_run_migrations(connection: Connection) -> None:
    """
    执行迁移的核心函数
    """
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=compare_schedule_defaults,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """
    异步模式：连接数据库并执行迁移
    """
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """
    在线模式：运行异步迁移
    """
    # 针对 Windows 的修复
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    asyncio.run(run_async_migrations())


# 判断运行模式
if "connection" in config.attributes:
    do_run_migrations(config.attributes["connection"])
elif context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()