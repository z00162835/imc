"""数据库引擎与会话。用 `create_all` 建表，不引入迁移工具。"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .agents import aico, analysis
from .world.models import Base, Partner
from .world.tools import Gateway

DEFAULT_URL = f"sqlite:///{Path(__file__).resolve().parent.parent / 'data' / 'imc.db'}"


def make_engine(url: str = DEFAULT_URL) -> Engine:
    if url.endswith(":memory:") or url == "sqlite://":
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, connect_args={"check_same_thread": False})


def make_sessions(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def init_world(engine: Engine, sessions: sessionmaker[Session]) -> None:
    """数据库为空时建种子并跑首轮评估。"""
    Base.metadata.create_all(engine)
    with sessions() as session:
        if session.scalars(select(Partner)).first() is None:
            aico.build_world(session)
        analysis.ensure_templates(session)
        Gateway(session).run_due_reports(analysis.ID)
        session.commit()


def reset_world(engine: Engine, sessions: sessionmaker[Session]) -> None:
    """演示重置：清空并按种子重建世界，重新评估，清空全部对话。"""
    Base.metadata.drop_all(engine)
    init_world(engine, sessions)
