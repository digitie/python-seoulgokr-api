"""서울 Open API 오류 타입."""

from __future__ import annotations

from collections.abc import Mapping

TRANSIENT_UPSTREAM_CODES = frozenset({"ERROR-500", "ERROR-600", "ERROR-601"})
UPSTREAM_QUOTA_CODES = frozenset({"ERROR-337"})
_QUOTA_MESSAGE_MARKERS = (
    "quota",
    "rate limit",
    "daily limit",
    "daily quota",
    "limit exceeded",
    "quota exceeded",
    "일일 한도",
    "일일 호출",
    "일일 제한",
    "일일 허용량",
    "요청 한도 초과",
    "요청 한도를 초과",
    "호출 한도 초과",
    "호출 한도를 초과",
    "호출 제한 초과",
    "호출 제한을 초과",
    "호출 횟수 초과",
    "호출 횟수를 초과",
    "호출량 초과",
    "호출량을 초과",
    "한도 소진",
)


def is_upstream_quota_error(code: str, message: str) -> bool:
    """서울 API의 quota 초과 응답인지 판별한다.

    ``ERROR-335``/``ERROR-336``은 호출 1회의 페이지 크기 오류이므로
    cooldown 대상에서 제외한다. 서울시가 일일 한도 초과에 사용하는
    ``ERROR-337``과 명시적인 quota 문구만 quota로 분류한다.
    """

    normalized_message = message.casefold()
    return code in UPSTREAM_QUOTA_CODES or any(
        marker in normalized_message for marker in _QUOTA_MESSAGE_MARKERS
    )


class SeoulGokrError(Exception):
    """provider 오류의 공통 기반 클래스."""


class SeoulConfigurationError(SeoulGokrError):
    """인증키·URL·호출 설정이 유효하지 않다."""


class SeoulRateLimitError(SeoulGokrError):
    """호출 간격 또는 동시성 제한으로 현재 호출을 수행할 수 없다."""

    def __init__(
        self,
        message: str,
        *,
        retry_after: float | None = None,
        status_code: int | None = None,
        request: Mapping[str, str] | None = None,
    ) -> None:
        self.retry_after = retry_after
        self.status_code = status_code
        self.request = dict(request or {})
        super().__init__(message)


class SeoulQuotaError(SeoulRateLimitError):
    """애플리케이션이 설정한 일일 예산을 소진했다."""


class SeoulParseError(SeoulGokrError):
    """응답 형식 또는 필드가 계약과 맞지 않는다."""


class SeoulSchemaDriftError(SeoulParseError):
    """원천 응답 형식이 바뀌었다 — 모델 필드의 원천 키가 응답 row 전체에서 사라졌다.

    값이 빈 것(``""``·null)은 정상이라 여기에 해당하지 않는다. 키 자체가 응답의 **모든**
    row에서 없을 때만 낸다. 메시지·속성에는 키 이름만 싣고 값은 싣지 않는다.
    """

    def __init__(
        self,
        service: str,
        missing: Mapping[str, tuple[str, ...]],
        unknown_keys: tuple[str, ...] = (),
    ) -> None:
        self.service = service
        self.missing: dict[str, tuple[str, ...]] = dict(missing)
        self.unknown_keys = tuple(unknown_keys)
        fields = ", ".join(
            f"{name}({'|'.join(aliases)})"
            for name, aliases in sorted(self.missing.items())
        )
        message = f"{service} 응답 형식 변경 — 원천 키가 사라진 필드: {fields}"
        if self.unknown_keys:
            message += f"; 처음 보는 키: {', '.join(self.unknown_keys)}"
        super().__init__(message)

    def __reduce__(
        self,
    ) -> tuple[
        type[SeoulSchemaDriftError],
        tuple[str, dict[str, tuple[str, ...]], tuple[str, ...]],
    ]:
        return (self.__class__, (self.service, self.missing, self.unknown_keys))


class SeoulHttpError(SeoulGokrError):
    """HTTP 오류다."""

    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        request: Mapping[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.request = dict(request or {})
        super().__init__(f"서울 Open API HTTP {status_code}: {message}")


class SeoulUpstreamError(SeoulGokrError):
    """HTTP 200 안에 담긴 서울 API application-level 오류다.

    ``failure_kind``는 일일 한도 초과(:func:`is_upstream_quota_error` — ``ERROR-337``이나
    명시적 quota 문구)일 때 ``"quota"``, 그 밖에는 ``None``이다. 소비자가 같은 날
    재시도해도 풀리지 않는 실패를 예외 타입이 아니라 이 속성으로 가를 수 있게 한다
    (형제 provider 라이브러리들의 ``failure_kind`` 규약과 같다).
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        service: str,
        request: Mapping[str, str] | None = None,
        retryable: bool = False,
    ) -> None:
        self.code = code
        self.message = message
        self.service = service
        self.request = dict(request or {})
        self.retryable = retryable
        self.failure_kind: str | None = (
            "quota" if is_upstream_quota_error(code, message) else None
        )
        super().__init__(f"서울 Open API {service} {code}: {message}")


class SeoulBookstoreSchemaError(SeoulSchemaDriftError):
    """서울 책방(OA-21062) 응답의 열·봉투 구조가 계약과 달라졌다(schema drift).

    범용 :class:`SeoulSchemaDriftError`보다 엄격하다 — **한 행이라도** 열이 빠지면 낸다
    (범용 규칙은 모든 행에서 사라진 키만). 전량 스냅샷이고 typed field에 기본값이 없어
    빠진 열을 ``None``으로 채울 수 없기 때문이다. ``schema_drift="warn"``이어도 낸다.

    ``missing``(부모 속성)은 열 이름 → ``(열 이름,)``이다. 추가로 ``missing_fields``는 모든
    행을 훑어 모은 누락 열(원천 정의 순서), ``affected_rows``는 하나 이상을 빠뜨린 행 수,
    ``total_rows``는 응답 행 수다. 값은 싣지 않는다.
    """

    def __init__(
        self,
        service: str,
        missing_fields: tuple[str, ...],
        affected_rows: int,
        total_rows: int,
        unknown_keys: tuple[str, ...] = (),
    ) -> None:
        super().__init__(service, {name: (name,) for name in missing_fields}, unknown_keys)
        self.missing_fields = tuple(missing_fields)
        self.affected_rows = affected_rows
        self.total_rows = total_rows
        self.args = (f"{self.args[0]} ({affected_rows}/{total_rows}행)",)

    def __reduce__(  # type: ignore[override]
        self,
    ) -> tuple[
        type[SeoulBookstoreSchemaError],
        tuple[str, tuple[str, ...], int, int, tuple[str, ...]],
    ]:
        return (
            self.__class__,
            (
                self.service,
                self.missing_fields,
                self.affected_rows,
                self.total_rows,
                self.unknown_keys,
            ),
        )


class SeoulBookstoreSnapshotError(SeoulParseError):
    """전량 순회가 선언 총계(``list_total_count``)와 맞지 않게 끝났다.

    중간에 총계가 바뀌었거나, 총계에 닿기 전에 빈 페이지·``INFO-200``이 왔거나,
    받은 행이 총계를 넘었거나, 총계가 호출자 상한을 넘었다.
    """
