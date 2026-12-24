import socket
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = SERVER_DIR.parent


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CROSSLAB_", env_file=SERVER_DIR / ".env", extra="ignore")

    database_url: str = ""
    data_dir: Path = SERVER_DIR / "data"
    admin_host: str = "127.0.0.1"
    admin_port: int = 8000
    agent_host: str = "0.0.0.0"
    agent_port: int = 8443
    public_host: str = ""
    # The page for phones and Chromebooks. 0 = off. Browsers only accept it without a warning when it has a certificate
    # they trust, so set the two files (for example from Let's Encrypt or the company's own CA).
    mobile_port: int = 0
    mobile_cert: str = ""
    mobile_key: str = ""
    mobile_url: str = ""
    require_mtls: bool = True
    background_jobs: bool = True

    @property
    def db_url(self) -> str:
        url = self.database_url or f"sqlite:///{self.data_dir / 'crosslab.db'}"
        # A relative SQLite path is relative to server/, not to wherever the process was started.
        if url.startswith("sqlite:///./"):
            url = f"sqlite:///{SERVER_DIR / url[len('sqlite:///./'):]}"
        return url

    @property
    def admin_tls(self) -> bool:
        return self.admin_host not in ("127.0.0.1", "localhost", "::1")

    @property
    def agent_url(self) -> str:
        return f"https://{self.public_host or lan_ip()}:{self.agent_port}"

    @property
    def mobile_link(self) -> str:
        return self.mobile_url.rstrip("/") or f"https://{self.public_host or lan_ip()}:{self.mobile_port}"

    def path(self, *parts: str) -> Path:
        p = self.data_dir.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


def lan_ip() -> str:
    """The address this machine uses for outgoing traffic. connect() on UDP sends nothing."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


config = Config()


def version() -> str:
    return (ROOT_DIR / "VERSION").read_text().strip()
