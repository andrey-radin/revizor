"""SQLite engine + async session. Единственный путь к данным."""
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

engine = create_async_engine(
    settings.database_url,
    echo=False,
    connect_args={"check_same_thread": False},
)

SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Создаёт таблицы, если их нет (для SQLite без Alembic на старте)."""
    from app.models import Base

    async with engine.begin() as conn:
        # WAL-режим для SQLite: конкурентные чтения во время записи сканов
        if settings.database_url.startswith("sqlite"):
            await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
            await conn.exec_driver_sql("PRAGMA synchronous=NORMAL")
            await conn.exec_driver_sql("PRAGMA busy_timeout=5000")
            # API и воркер могут одновременно открывать старую базу.
            await conn.exec_driver_sql("BEGIN IMMEDIATE")
        await conn.run_sync(Base.metadata.create_all)
        if settings.database_url.startswith("sqlite"):
            await _upgrade_scan_tables(conn)
    await seed_dictionaries()


async def _upgrade_scan_tables(conn) -> None:
    additions = {
        "scans": {"render_mode": "VARCHAR(12) NOT NULL DEFAULT 'standard'"},
        "pages": {"http_status": "INTEGER", "fetch_engine": "VARCHAR(20)",
                  "elapsed_ms": "INTEGER", "links_count": "INTEGER"},
        "violations": {"location": "VARCHAR(50)", "block_hash": "VARCHAR(64)",
                       "check_id": "VARCHAR(100)"},
    }
    for table, columns in additions.items():
        fields = await conn.exec_driver_sql(f"PRAGMA table_info({table})")
        existing = {row[1] for row in fields}
        for name, definition in columns.items():
            if name not in existing:
                await conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


OFFICIAL_DICTIONARIES = [
    ("Орфографический словарь русского языка", "Распоряжение Правительства РФ №1102-р от 30.04.2025"),
    ("Орфоэпический словарь русского языка", "Распоряжение Правительства РФ №1102-р от 30.04.2025"),
    ("Словарь иностранных слов", "Распоряжение Правительства РФ №1102-р от 30.04.2025"),
    ("Толковый словарь государственного языка РФ. Часть 1 (А–Н)", "Распоряжение Правительства РФ №1102-р от 30.04.2025"),
    ("Толковый словарь государственного языка РФ. Часть 2 (О–Я)", "Распоряжение Правительства РФ №1102-р от 30.04.2025"),
    ("Словарь антонимов", "Распоряжение Правительства РФ №757-р от 06.04.2026"),
    ("Словарь паронимов", "Распоряжение Правительства РФ №757-р от 06.04.2026"),
    ("Словарь синонимов", "Распоряжение Правительства РФ №757-р от 06.04.2026"),
    ("Словарь сокращений", "Распоряжение Правительства РФ №757-р от 06.04.2026"),
    ("Словарь топонимов", "Распоряжение Правительства РФ №1406-р от 08.06.2026"),
    ("Словарь аббревиатур", "Распоряжение Правительства РФ №1406-р от 08.06.2026"),
    ("Словарь омонимов", "Распоряжение Правительства РФ №1406-р от 08.06.2026"),
    ("Фразеологический словарь", "Распоряжение Правительства РФ №1406-р от 08.06.2026"),
]


async def seed_dictionaries() -> None:
    """Синхронизирует список нормативных словарей с официальным перечнем."""
    from sqlalchemy import delete, select

    from app.models import DictionaryMeta

    async with SessionLocal() as s:
        existing = {
            r.name: r
            for r in (await s.execute(select(DictionaryMeta))).scalars().all()
        }
        wanted = {name for name, _ in OFFICIAL_DICTIONARIES}
        for name in list(existing):
            if name not in wanted:
                await s.delete(existing[name])
        for name, source in OFFICIAL_DICTIONARIES:
            if name not in existing:
                s.add(DictionaryMeta(name=name, source=source))
        await s.commit()
