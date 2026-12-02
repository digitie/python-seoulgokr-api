"""실제 응답 표본(2026-12-02, 공개 ``sample`` 키로 받은 읽기 전용 GET)과 row 헬퍼."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from seoulgokr.parsers.services import SUBWAY_ARRIVAL_FIELDS

SAMPLE_DIR = Path(__file__).parent / "data" / "live_2026-12-02"


def load_json(name: str) -> dict[str, Any]:
    value = json.loads((SAMPLE_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def load_bytes(name: str) -> bytes:
    return (SAMPLE_DIR / name).read_bytes()


def arrival_row(station_name: str) -> dict[str, Any]:
    """모든 원천 키를 빈 값으로 싣는 도착정보 row — 형식 변경 검사를 통과한다."""

    row: dict[str, Any] = {aliases[0]: "" for aliases in SUBWAY_ARRIVAL_FIELDS.values()}
    row.pop("arvlMsg1")
    row.update({"statnNm": station_name, "arvlMsg2": ""})
    return row
