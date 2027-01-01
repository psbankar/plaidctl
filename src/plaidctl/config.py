"""Environment-driven configuration for plaidctl."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DATA_DIR = os.path.join(os.path.expanduser("~"), ".local", "share", "plaidctl")
DEFAULT_ENV = "production"


class ConfigError(RuntimeError):
    """Raised when required Plaid credentials are missing."""


@dataclass(frozen=True)
class PlaidConfig:
    client_id: str
    secret: str
    env: str = DEFAULT_ENV
    data_dir: Path = Path(DEFAULT_DATA_DIR)

    @classmethod
    def from_env(cls) -> "PlaidConfig":
        client_id = os.environ.get("PLAID_CLIENT_ID", "").strip()
        secret = os.environ.get("PLAID_SECRET", "").strip()
        missing = [n for n, v in (("PLAID_CLIENT_ID", client_id), ("PLAID_SECRET", secret)) if not v]
        if missing:
            raise ConfigError("missing required environment: " + ", ".join(missing))
        env = os.environ.get("PLAID_ENV", DEFAULT_ENV).strip().lower() or DEFAULT_ENV
        if env not in ("production", "sandbox"):
            raise ConfigError(f"PLAID_ENV must be production or sandbox, got {env!r}")
        data_dir = Path(os.environ.get("PLAID_DATA_DIR", DEFAULT_DATA_DIR)).expanduser()
        return cls(client_id=client_id, secret=secret, env=env, data_dir=data_dir)

    @property
    def host(self) -> str:
        return "https://production.plaid.com" if self.env == "production" else "https://sandbox.plaid.com"
