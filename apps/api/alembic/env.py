from logging.config import fileConfig

from alembic import context

import app.models  # noqa: F401  モデルを読み込んで metadata に登録する
from app.db import Base, UTCDateTime, engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):
    """マイグレーションにアプリ独自の型を書き出さず、DB の型（DateTime）として書く。"""
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run_migrations_offline() -> None:
    """DB接続なしで接続先方言に合ったマイグレーションSQLを生成する。"""
    context.configure(
        url=str(engine.url),
        target_metadata=target_metadata,
        literal_binds=True,
        # ADR-0006: SQLite3 は ALTER TABLE の制限が多いため batch モードを使う。
        render_as_batch=True,
        render_item=render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """DBへ接続してモデルのメタデータに基づくマイグレーションを実行する。"""
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
