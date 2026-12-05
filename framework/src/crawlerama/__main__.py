"""Entry point: ``crawlerama`` or ``python -m crawlerama`` starts the web application."""

from __future__ import annotations

import uvicorn

from crawlerama.config import get_settings


def main() -> None:
    settings = get_settings()
    print(f"Crawlerama is running at http://{settings.host}:{settings.port}")
    uvicorn.run(
        "crawlerama.api.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
