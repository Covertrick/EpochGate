"""Load only explicit model settings from the workspace .env without executing shell code."""

import os
from pathlib import Path
import shlex

KEY_NAMES = ("DEEPSEEK_API_KEY", "DS_API_KEY", "EPOCHGATE_API_KEY")
SETTING_NAMES = (*KEY_NAMES, "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL")


def load_config():
    path = Path(__file__).resolve().parents[3] / ".env"
    if path.is_file():
        for line in path.read_text().splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("export "):
                stripped = stripped[7:]
            name, separator, value = stripped.partition("=")
            name = name.strip()
            if not separator or name not in SETTING_NAMES:
                continue
            values = shlex.split(value, comments=True, posix=True)
            if len(values) > 1:
                raise ValueError(f"Invalid .env format for {name}; quote values containing spaces")
            if values and not os.environ.get(name):
                os.environ[name] = values[0]
    key = next((os.environ[name] for name in KEY_NAMES if os.environ.get(name)), None)
    if not key or key == "YOUR_DEEPSEEK_API_KEY":
        raise RuntimeError("DeepSeek credential is not configured")
    return key


def redact(value):
    text = str(value)
    for name in KEY_NAMES:
        secret = os.environ.get(name)
        if secret:
            text = text.replace(secret, "[redacted]")
    return text
