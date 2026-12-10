"""공용 원자적 JSON 영구 저장 및 프록시 주소 검증 유틸리티."""

import json
import os
import tempfile
from pathlib import Path
from typing import Any

ALLOWED_PROXY_SCHEMES = ("http://", "https://", "socks5://", "socks5h://")


def atomic_write_json(path: str | Path, payload: Any, indent: int = 2) -> None:
    """임시 파일에 JSON을 기록한 뒤 os.replace()로 원자적으로 교체합니다."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target.parent),
            suffix=".tmp",
            delete=False,
        ) as stream:
            temp_path = stream.name
            json.dump(payload, stream, indent=indent, ensure_ascii=False)
        os.replace(temp_path, target)
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


def validate_proxy_url(proxy_url: str, label: str = "프록시") -> str:
    """프록시 URL을 정규화하고 지원 스킴(http/https/socks5/socks5h)을 검증합니다."""
    cleaned = str(proxy_url or "").strip()
    if cleaned and not cleaned.lower().startswith(ALLOWED_PROXY_SCHEMES):
        raise ValueError(
            f"{label} 주소는 http://, https://, socks5:// 또는 socks5h:// 형식이어야 합니다."
        )
    return cleaned
