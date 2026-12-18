from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Локальная SQLite — ноль внешних сервисов
    database_url: str = f"sqlite+aiosqlite:///{DATA_DIR / 'revizor.db'}"

    # Безопасность: инструмент локальный, auth отсутствует по дизайну.
    # Не выставляйте порт наружу — API не имеет аутентификации.

    # Порт API (8000 часто занят другими проектами — 8010 свободен)
    port: int = 8010

    # Лимиты сканирования
    max_depth_limit: int = 5
    max_pages_limit: int = 500
    max_file_size_mb: int = 20

    # Аудит сайта: сколько страниц обходить для статических проверок
    audit_max_pages: int = 10
    audit_render_mode: str = "standard"  # fast | standard | full
    # Скриншоты состояний согласия (не в БД: PNG на диске)
    audit_shots_dir: Path = DATA_DIR / "audit-shots"

    # Скрапер
    fetch_timeout_s: float = 30.0
    page_delay_s: float = 0.5          # вежливая пауза между запросами
    max_concurrency: int = 3           # параллельных страниц
    stealth_fallback: bool = True      # StealthyFetcher для JS-сайтов

    # Корзины static SPA
    frontend_dist: Path = BASE_DIR / "app" / "static"

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]


settings = Settings()
