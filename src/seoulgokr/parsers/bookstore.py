"""서울 책방(서점) 현황정보(`OA-21062`, ``TbSlibBookstoreInfo``) 엄격 파서.

이 서비스는 소비 프로젝트가 **전량 스냅샷**으로 적재한다. 그래서 다른 서비스 파서보다
엄격하다.

- 문서화된 열 하나라도 어느 행에서 빠지면 :class:`~seoulgokr.errors.SeoulBookstoreSchemaError`다.
  열 누락을 ``None``으로 채우면 원천의 열 개명·삭제가 "값 없음"으로 위장되어 조용히
  적재된다. 열 이름은 **정확히** 대조한다(대소문자 포함) — 소비자가 raw row를 열
  이름으로 읽기 때문이다.
- ``INFO-000`` 응답에 ``list_total_count``가 없으면 같은 오류다. 전량 순회의 완결
  판정이 그 값에 기대기 때문이다.
- 값의 타입이 계약과 다르면(일련번호가 정수가 아님, 좌표가 수가 아님, 텍스트 열에
  object/list) :class:`~seoulgokr.errors.SeoulParseError`다.
- 문서에 없는 **추가** 열은 허용하고 ``raw``에 보존한다 — 정보를 잃지 않는다.

범용 drift 감지(모든 행에서 사라진 키만 오류, 일부 행의 누락은 희소 필드로 허용, 설정으로
경고 전환 가능)보다 엄격하다. 이 서비스의 typed 필드에는 기본값이 없으므로 한 행의 열
누락도 ``None``으로 채우지 않고 거절한다 — 경고 모드에서도 같다.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Final

from ..errors import SeoulBookstoreSchemaError, SeoulParseError
from ..models.bookstore import SeoulBookstore
from .common import ParsedEnvelope, extract_envelope
from .schema_drift import MAX_UNKNOWN_KEYS, SchemaDriftMode, logger

BOOKSTORE_SOURCE_ID: Final = "OA-21062"
BOOKSTORE_SERVICE: Final = "TbSlibBookstoreInfo"

#: 원천 출력 정의의 열 — 2026-09-19 live 응답 행이 정확히 이 12열이었다.
BOOKSTORE_FIELDS: Final[tuple[str, ...]] = (
    "STORE_SEQ_NO",
    "STORE_NAME",
    "GU_CODE",
    "CODE_VALUE",
    "ADRES",
    "TEL_NO",
    "HMPG_URL",
    "STORE_TYPE",
    "STORE_TYPE_NAME",
    "XCNTS",
    "YDNTS",
    "SNS",
)


def parse_bookstores(
    payload: Mapping[str, Any],
    *,
    max_items: int | None = None,
    schema_drift: SchemaDriftMode = "raise",
) -> tuple[ParsedEnvelope, tuple[SeoulBookstore, ...]]:
    """한 페이지를 엄격하게 파싱한다.

    ``schema_drift``는 ``_query``가 모든 파서에 넘기는 공통 키워드라 받기만 한다 — 이
    서비스는 ``"warn"``이어도 열 누락을 거절한다(모듈 docstring). 거절 전에 범용 drift
    감지와 같은 ``seoulgokr`` logger에 WARNING을 남긴다.
    """

    del schema_drift
    envelope = extract_envelope(payload, service=BOOKSTORE_SERVICE, max_rows=max_items)
    if envelope.result_code == "INFO-200":
        return envelope, ()
    if envelope.list_total_count is None:
        _raise_drift(
            SeoulBookstoreSchemaError(
                service=BOOKSTORE_SERVICE,
                missing_fields=("list_total_count",),
                affected_rows=0,
                total_rows=len(envelope.rows),
            )
        )
    _require_fields(envelope.rows)
    return envelope, tuple(_bookstore(row) for row in envelope.rows)


def _require_fields(rows: tuple[Mapping[str, Any], ...]) -> None:
    missing: set[str] = set()
    affected = 0
    for row in rows:
        row_missing = [name for name in BOOKSTORE_FIELDS if name not in row]
        if row_missing:
            affected += 1
            missing.update(row_missing)
    if missing:
        unknown = sorted({str(key) for row in rows for key in row} - set(BOOKSTORE_FIELDS))
        _raise_drift(
            SeoulBookstoreSchemaError(
                service=BOOKSTORE_SERVICE,
                missing_fields=tuple(name for name in BOOKSTORE_FIELDS if name in missing),
                affected_rows=affected,
                total_rows=len(rows),
                unknown_keys=tuple(unknown[:MAX_UNKNOWN_KEYS]),
            )
        )


def _raise_drift(error: SeoulBookstoreSchemaError) -> None:
    """범용 drift 감지와 같이 ``seoulgokr`` logger에 WARNING을 남기고 던진다(값 없는 메시지)."""

    logger.warning(str(error))
    raise error


def _bookstore(row: Mapping[str, Any]) -> SeoulBookstore:
    seq = _store_seq_no(row["STORE_SEQ_NO"])
    return SeoulBookstore(
        store_seq_no=seq,
        store_name=_text(row, "STORE_NAME", seq),
        gu_code=_text(row, "GU_CODE", seq),
        district_name=_text(row, "CODE_VALUE", seq),
        address=_text(row, "ADRES", seq),
        phone=_text(row, "TEL_NO", seq),
        homepage_url=_text(row, "HMPG_URL", seq),
        store_type=_text(row, "STORE_TYPE", seq),
        store_type_name=_text(row, "STORE_TYPE_NAME", seq),
        latitude=_coordinate(row, "XCNTS", seq),
        longitude=_coordinate(row, "YDNTS", seq),
        sns_url=_text(row, "SNS", seq),
        raw=dict(row),
    )


def _store_seq_no(value: Any) -> int:
    """JSON은 ``2283.0``(number), XML은 ``"2283"``(text)로 온다 — 정수만 받는다."""

    if isinstance(value, bool):
        raise SeoulParseError(f"{BOOKSTORE_SERVICE} STORE_SEQ_NO가 정수가 아닙니다")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    raise SeoulParseError(f"{BOOKSTORE_SERVICE} STORE_SEQ_NO가 정수가 아닙니다")


def _text(row: Mapping[str, Any], name: str, seq: int) -> str | None:
    value = row[name]
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        raise SeoulParseError(
            f"{BOOKSTORE_SERVICE} {name}가 텍스트가 아닙니다 (STORE_SEQ_NO={seq})"
        )
    text = str(value).strip()
    return text or None


def _coordinate(row: Mapping[str, Any], name: str, seq: int) -> float | None:
    value = row[name]
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    parsed: float | None = None
    if isinstance(value, int | float) and not isinstance(value, bool):
        parsed = float(value)
    elif isinstance(value, str):
        try:
            parsed = float(value.strip())
        except ValueError:
            parsed = None
    if parsed is None or not math.isfinite(parsed):
        raise SeoulParseError(
            f"{BOOKSTORE_SERVICE} {name}가 좌표 수가 아닙니다 (STORE_SEQ_NO={seq})"
        )
    return parsed
