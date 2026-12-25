"""Sessions and tenant isolation.

Every transaction runs as the restricted role `supportiq_app`. Row-level security
then limits it to the organization in `app.org`. If a code path forgets to set the
organization, it sees no tenant rows at all.

`system_session` keeps the login role and is only for sign-in, platform admin,
migrations, seeding, and for finding which organizations a scheduled job must visit.
"""
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

APP_ROLE = "supportiq_app"
engine = create_engine(settings.DATABASE_URL, pool_pre_ping=True, pool_size=10, max_overflow=10)
Maker = sessionmaker(engine, expire_on_commit=False)


@event.listens_for(Session, "after_begin")
def _enter_tenant(session: Session, _tx, conn) -> None:
    conn.execute(text("SET LOCAL lock_timeout = '10s'"))
    org = session.info.get("org")
    if org is not None:
        conn.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
        conn.execute(text("SELECT set_config('app.org', :o, true)"), {"o": str(org)})


@event.listens_for(Session, "after_commit")
def _run_after_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return
    for fn in session.info.pop("after_commit", []):
        fn()


@event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    session.info.pop("after_commit", None)


def after_commit(db: Session, fn: Callable[[], None]) -> None:
    """Messages and jobs leave only once the data they describe is saved."""
    db.info.setdefault("after_commit", []).append(fn)


@contextmanager
def tenant_session(org: uuid.UUID) -> Iterator[Session]:
    with Maker(info={"org": org}) as db:
        yield db


@contextmanager
def system_session() -> Iterator[Session]:
    with Maker() as db:
        yield db
