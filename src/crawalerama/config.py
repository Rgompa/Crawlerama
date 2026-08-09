"""Runtime configuration loaded from environment variables or an optional .env file."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration for authorized crawl and OpenAI analysis."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str
    openai_model: str = "gpt-5.6-terra"
    crawler_username: str | None = None
    crawler_password: str | None = None
    crawler_login_url: str | None = None
    crawler_username_selector: str = "input[name='username']"
    crawler_password_selector: str = "input[type='password']"
    crawler_submit_selector: str = "button[type='submit']"

    def has_login_configuration(self) -> bool:
        return all(
            (self.crawler_username, self.crawler_password, self.crawler_login_url)
        )


def ensure_output_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
