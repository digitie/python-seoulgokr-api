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

## 식별 키와 값 키

"모든 row에서 없다"는 row가 1개뿐인 응답(단건 조회·citydata 장소 객체)에서는 "이 row에
없다"와 같아진다. 그래서 서비스마다 식별 키(``identity`` — id·이름·수신 시각처럼 row마다 반드시
오는 키)를 정하고, 그 밖의 값 키(속도·통행시간·주소·안내 문구 등)는 응답 row가
:data:`MIN_ROWS_FOR_VALUE_KEYS`(3)개 이상일 때만 검사한다.

형식 변경은 ``warnings``(기본 필터는 같은 위치 경고를 한 번만 보여 준다)와 별도로
``logging.getLogger("seoulgokr")``에 매번 WARNING으로 남긴다(값 없는 같은 메시지).
"""

from __future__ import annotations

import difflib
import logging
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
MIN_ROWS_FOR_VALUE_KEYS = 3
"""값 키를 검사하는 최소 응답 row 수. 식별 키는 row 1개부터 검사한다."""

logger = logging.getLogger("seoulgokr")


class SeoulSchemaDriftWarning(UserWarning):
    """``schema_drift="warn"``일 때 형식 변경을 알리는 경고."""


def check_schema_drift(
    rows: Iterable[Mapping[str, Any]],
    *,
    service: str,
    fields: FieldAliases,
    identity: Iterable[str],
    optional: Iterable[str] = (),
    mode: SchemaDriftMode = "raise",
) -> None:
    """응답 row 전체에서 기대 필드의 원천 키가 통째로 사라졌는지 본다.

    ``identity`` 필드는 항상, 나머지(값 키)는 row가 :data:`MIN_ROWS_FOR_VALUE_KEYS`개 이상일
    때만 본다.
    """

    present: set[str] = set()
    original: dict[str, str] = {}
    row_count = 0
    for row in rows:
        row_count += 1
        for key in row:
            normalized = normalize_key(str(key))
            present.add(normalized)
            original.setdefault(normalized, str(key))
    if not row_count:
        return
    identity_fields = set(identity)
    unknown_fields = identity_fields - set(fields)
    if unknown_fields:
        raise ValueError(f"unknown identity fields: {sorted(unknown_fields)}")
    check_values = row_count >= MIN_ROWS_FOR_VALUE_KEYS
    skip = set(optional)
    missing = {
        name: aliases
        for name, aliases in fields.items()
        if name not in skip
        and (check_values or name in identity_fields)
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
    logger.warning(str(error))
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
