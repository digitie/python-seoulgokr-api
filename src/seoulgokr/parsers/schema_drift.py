"""원천 응답 형식 변경(schema drift) 감지.

공공 API 원천은 필드 이름을 예고 없이 바꾼다. 파서는 ``text_value(row, "옛이름")``처럼
alias로 읽고 없으면 ``None``을 넣으므로, 이름이 바뀌면 오류 없이 모든 row가 ``None``이
된다. 여기서는 **키 부재와 값 비어 있음을 구분**한다.

- 값이 빈 것(``""``·null)은 정상이다 — 원천이 키를 보냈다.
- 응답 row가 1개 이상인데 어떤 필드의 alias가 **모든 row에서** 키로 없으면 형식 변경이다.
  일부 row에서만 없는 것은 희소 필드라 정상이다.
- 알려진 alias 밖의 새 키는 그것만으로 실패시키지 않는다. 형식 변경을 낼 때 메시지에
  같이 싣는다(최대 :data:`MAX_UNKNOWN_KEYS`개, 사라진 alias와 닮은 키 먼저) — 바뀐 이름을
  찾는 단서다.

키 비교는 파서의 ``first_value``와 같은 정규화(소문자·영숫자만)를 쓴다.
"""

from __future__ import annotations

import difflib
import warnings
from collections.abc import Iterable, Mapping
from typing import Any, Literal

from ..errors import SeoulSchemaDriftError
from .common import normalize_key

SchemaDriftMode = Literal["raise", "warn"]
"""``raise``(기본) — :class:`SeoulSchemaDriftError`. ``warn`` — 경고만 낸다."""

FieldAliases = Mapping[str, tuple[str, ...]]
"""모델 필드 이름 → 원천 키 alias 목록."""

MAX_UNKNOWN_KEYS = 10


class SeoulSchemaDriftWarning(UserWarning):
    """``schema_drift="warn"``일 때 형식 변경을 알리는 경고."""


def check_schema_drift(
    rows: Iterable[Mapping[str, Any]],
    *,
    service: str,
    fields: FieldAliases,
    optional: Iterable[str] = (),
    mode: SchemaDriftMode = "raise",
) -> None:
    """응답 row 전체에서 기대 필드의 원천 키가 통째로 사라졌는지 본다."""

    present: set[str] = set()
    original: dict[str, str] = {}
    seen_row = False
    for row in rows:
        seen_row = True
        for key in row:
            normalized = normalize_key(str(key))
            present.add(normalized)
            original.setdefault(normalized, str(key))
    if not seen_row:
        return
    skip = set(optional)
    missing = {
        name: aliases
        for name, aliases in fields.items()
        if name not in skip
        and not any(normalize_key(alias) in present for alias in aliases)
    }
    if not missing:
        return
    known = {normalize_key(alias) for aliases in fields.values() for alias in aliases}
    unknown = _rank_unknown(
        sorted(original[key] for key in present - known),
        [alias for aliases in missing.values() for alias in aliases],
    )
    error = SeoulSchemaDriftError(service, missing, unknown)
    if mode == "raise":
        raise error
    warnings.warn(str(error), SeoulSchemaDriftWarning, stacklevel=3)


def _rank_unknown(unknown: list[str], missing_aliases: list[str]) -> tuple[str, ...]:
    """처음 보는 키 중 사라진 alias와 닮은 것을 앞에 둔다 — 바뀐 이름 후보다."""

    lowered = {key.lower(): key for key in unknown}
    similar: list[str] = []
    for alias in missing_aliases:
        for match in difflib.get_close_matches(alias.lower(), list(lowered), n=3, cutoff=0.6):
            if lowered[match] not in similar:
                similar.append(lowered[match])
    rest = [key for key in unknown if key not in similar]
    return tuple((similar + rest)[:MAX_UNKNOWN_KEYS])
