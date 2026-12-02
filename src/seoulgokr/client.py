"""서울 열린데이터광장 교통정보 API facade."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any, Final, Self, TypeVar

import httpx

from .config import SeoulOpenDataConfig
from .errors import (
    SeoulBookstoreSnapshotError,
    SeoulConfigurationError,
    SeoulParseError,
    SeoulUpstreamError,
    is_upstream_quota_error,
)
from .models import (
    CityData,
    ParkingLot,
    ParkingRealtime,
    SeoulApiResult,
    SubwayArrival,
    SubwayPosition,
    TrafficInfo,
)
from .models.bookstore import SeoulBookstore
from .parsers import (
    ParsedEnvelope,
    parse_citydata,
    parse_parking_lots,
    parse_parking_realtime,
    parse_payload,
    parse_subway_arrivals,
    parse_subway_positions,
    parse_traffic_info,
)
from .parsers.bookstore import (
    BOOKSTORE_SERVICE,
    BOOKSTORE_SOURCE_ID,
    parse_bookstores,
)
from .redaction import redact_value
from .transport import AsyncSeoulTransport, RetryBudget, TransportResponse

T = TypeVar("T")

#: 서울 Open API 한 호출의 행 상한. 넘기면 upstream이 ``ERROR-336``으로 거절한다.
BOOKSTORE_MAX_PAGE_SIZE: Final = 1000

#: 전량 순회의 기본 선언 총계 상한. 2026-09-19 live 총계 606건의 30배가 넘는다 —
#: 무한 순회·비정상 총계 차단용이지 수집량 조절 손잡이가 아니다.
BOOKSTORE_DEFAULT_MAX_ITEMS: Final = 20_000


class SeoulOpenDataClient:
    """서울 교통 관련 OpenAPI를 typed result로 제공한다.

    provider는 저장소나 scheduler를 소유하지 않는다. 호출자는 반환된
    ``SeoulApiResult.items``와 ``raw_payload``를 필요한 DB에 적재할 수 있다.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        subway_api_key: str | None = None,
        config: SeoulOpenDataConfig | None = None,
        http_client: httpx.AsyncClient | None = None,
        transport: AsyncSeoulTransport | None = None,
    ) -> None:
        if transport is not None:
            if api_key is not None or subway_api_key is not None:
                raise ValueError(
                    "transport와 api_key/subway_api_key를 동시에 지정할 수 없습니다"
                )
            if config is None:
                config = transport.config
            else:
                try:
                    validated_config = config.validated_copy()
                finally:
                    config = None  # type: ignore[assignment]
                if validated_config != transport.config:
                    raise ValueError("config와 transport.config가 일치해야 합니다")
        elif config is None:
            config = SeoulOpenDataConfig.from_env(
                api_key=api_key, subway_api_key=subway_api_key
            )
        elif api_key is not None or subway_api_key is not None:
            raise ValueError(
                "config과 api_key/subway_api_key를 동시에 지정할 수 없습니다"
            )
        if transport is None:
            assert config is not None
            try:
                created_transport = AsyncSeoulTransport(config, http_client=http_client)
            finally:
                config = None  # type: ignore[assignment]
            self.transport = created_transport
        else:
            self.transport = transport
        self.config = self.transport.config
        self._owns_transport = transport is None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._owns_transport:
            await self.transport.aclose()

    async def traffic_info(
        self,
        link_id: str,
        *,
        start_index: int = 1,
        end_index: int = 5,
        response_format: str = "xml",
    ) -> SeoulApiResult[TrafficInfo]:
        """`OA-13291` 서울시 실시간 도로 소통 정보를 조회한다."""

        response_format = _normalize_response_format(
            response_format, allowed={"xml"}, service="TrafficInfo"
        )

        return await self._query(
            source_id="OA-13291",
            service="TrafficInfo",
            parser=parse_traffic_info,
            api="general",
            response_format=response_format,
            start_index=start_index,
            end_index=end_index,
            filter_value=link_id,
        )

    async def subway_arrivals(
        self,
        station_name: str,
        *,
        start_index: int = 0,
        end_index: int = 5,
        response_format: str = "json",
    ) -> SeoulApiResult[SubwayArrival]:
        """`OA-12764` 역명 기준 서울 지하철 실시간 도착정보를 조회한다."""

        response_format = _normalize_response_format(
            response_format, allowed={"json", "xml"}, service="realtimeStationArrival"
        )

        return await self._query(
            source_id="OA-12764",
            service="realtimeStationArrival",
            parser=parse_subway_arrivals,
            api="subway",
            response_format=response_format,
            start_index=start_index,
            end_index=end_index,
            filter_value=station_name,
        )

    async def subway_arrivals_all(
        self,
        *,
        response_format: str = "json",
        max_items: int | None = None,
    ) -> SeoulApiResult[SubwayArrival]:
        """`OA-15799` 전체역 도착 API를 조회한다.

        이 endpoint는 일반 역조회와 달리 문서 샘플이 pagination segment 없는
        ``realtimeStationArrival/ALL`` 형태다. 반환 건수가 클 수 있으므로 호출
        간격과 일일 예산을 반드시 운영 설정으로 지정해야 한다.
        """

        response_format = _normalize_response_format(
            response_format,
            allowed={"json", "xml"},
            service="realtimeStationArrival/ALL",
        )
        if not self.config.allow_all_station_arrivals:
            raise SeoulConfigurationError(
                "전체역 도착 API는 allow_all_station_arrivals=True로 명시적으로 활성화해야 합니다"
            )
        if (
            self.config.subway_key is not None
            and self.config.subway_key.get_secret_value() == "sample"
        ):
            raise SeoulConfigurationError(
                "sample 지하철 키로는 전체역 도착 API를 사용할 수 없습니다"
            )
        if max_items is not None and max_items <= 0:
            raise SeoulConfigurationError("max_items는 양수여야 합니다")
        effective_max_items = min(
            max_items or self.config.all_station_arrivals_max_items,
            self.config.all_station_arrivals_max_items,
        )

        return await self._query(
            source_id="OA-15799",
            service="realtimeStationArrival/ALL",
            parser=parse_subway_arrivals,
            api="subway",
            response_format=response_format,
            include_pagination=False,
            max_items=effective_max_items,
        )

    async def subway_positions(
        self,
        line_name: str,
        *,
        start_index: int = 0,
        end_index: int = 5,
        response_format: str = "json",
    ) -> SeoulApiResult[SubwayPosition]:
        """`OA-12601` 공식 지하철 노선명 기준 열차 위치를 조회한다."""

        response_format = _normalize_response_format(
            response_format, allowed={"json", "xml"}, service="realtimePosition"
        )

        return await self._query(
            source_id="OA-12601",
            service="realtimePosition",
            parser=parse_subway_positions,
            api="subway",
            response_format=response_format,
            start_index=start_index,
            end_index=end_index,
            filter_value=line_name,
        )

    async def parking_realtime(
        self,
        address: str = "",
        *,
        start_index: int = 1,
        end_index: int = 1000,
        response_format: str = "json",
    ) -> SeoulApiResult[ParkingRealtime]:
        """`OA-21709` 서울시 공영주차장 실시간 주차대수를 조회한다."""

        response_format = _normalize_response_format(
            response_format, allowed={"json", "xml"}, service="GetParkingInfo"
        )

        return await self._query(
            source_id="OA-21709",
            service="GetParkingInfo",
            parser=parse_parking_realtime,
            api="general",
            response_format=response_format,
            start_index=start_index,
            end_index=end_index,
            filter_value=address,
        )

    async def parking_lots(
        self,
        address: str = "",
        *,
        start_index: int = 1,
        end_index: int = 1000,
        response_format: str = "json",
    ) -> SeoulApiResult[ParkingLot]:
        """`OA-13122` 서울시 공영주차장 기준정보를 조회한다."""

        response_format = _normalize_response_format(
            response_format, allowed={"json", "xml"}, service="GetParkInfo"
        )

        return await self._query(
            source_id="OA-13122",
            service="GetParkInfo",
            parser=parse_parking_lots,
            api="general",
            response_format=response_format,
            start_index=start_index,
            end_index=end_index,
            filter_value=address,
        )

    async def bookstores(
        self,
        *,
        start_index: int = 1,
        end_index: int = BOOKSTORE_MAX_PAGE_SIZE,
        response_format: str = "json",
    ) -> SeoulApiResult[SeoulBookstore]:
        """`OA-21062` 서울 책방(서점) 현황정보 한 페이지를 조회한다.

        열 누락·봉투 누락은 ``SeoulBookstoreSchemaError``로 거절한다(``None``으로
        채우지 않는다). 전량이 필요하면 :meth:`iter_bookstore_pages`를 쓴다.
        """

        response_format = _normalize_response_format(
            response_format, allowed={"json", "xml"}, service=BOOKSTORE_SERVICE
        )

        return await self._query(
            source_id=BOOKSTORE_SOURCE_ID,
            service=BOOKSTORE_SERVICE,
            parser=parse_bookstores,
            api="general",
            response_format=response_format,
            start_index=start_index,
            end_index=end_index,
            filter_value="",
        )

    async def iter_bookstore_pages(
        self,
        *,
        page_size: int = BOOKSTORE_MAX_PAGE_SIZE,
        max_items: int = BOOKSTORE_DEFAULT_MAX_ITEMS,
        response_format: str = "json",
    ) -> AsyncIterator[SeoulApiResult[SeoulBookstore]]:
        """`OA-21062` 전량을 페이지 단위로 순회하고 선언 총계와 대조한다.

        - 다음 페이지는 **받은 행 수**로 전진한다(총계로 건너뛰지 않는다).
        - 첫 페이지의 ``list_total_count``가 기준이다. 이후 페이지의 총계가 다르거나,
          총계에 닿기 전에 빈 페이지·``INFO-200``이 오거나, 받은 행이 총계를 넘으면
          ``SeoulBookstoreSnapshotError``다. 선언 총계가 ``max_items``를 넘어도 같다.
        - 첫 요청이 ``INFO-200``이거나 총계가 0이면 페이지 없이 끝난다. 빈 스냅샷을
          실패로 볼지는 호출자가 정한다.

        예외는 마지막 페이지를 내보낸 **뒤**에도 날 수 있으므로, 전량 스냅샷으로
        적재하는 호출자는 순회가 정상 종료한 뒤에만 완결로 봐야 한다.
        """

        if not 1 <= page_size <= BOOKSTORE_MAX_PAGE_SIZE:
            raise SeoulConfigurationError(
                f"page_size는 1~{BOOKSTORE_MAX_PAGE_SIZE}여야 합니다"
            )
        if max_items < 1:
            raise SeoulConfigurationError("max_items는 양수여야 합니다")
        received = 0
        declared: int | None = None
        while True:
            start = received + 1
            page = await self.bookstores(
                start_index=start,
                end_index=start + page_size - 1,
                response_format=response_format,
            )
            if page.result_code == "INFO-200":
                if declared is None or received == declared:
                    return
                raise SeoulBookstoreSnapshotError(
                    f"{BOOKSTORE_SERVICE} 순회가 총계 {declared}건 중 {received}건에서 "
                    "INFO-200으로 끝났습니다"
                )
            total = page.list_total_count
            assert total is not None  # parse_bookstores가 INFO-000에서 보장한다
            if declared is None:
                if total > max_items:
                    raise SeoulBookstoreSnapshotError(
                        f"{BOOKSTORE_SERVICE} 선언 총계 {total}건이 상한 {max_items}건을 넘습니다"
                    )
                declared = total
            elif total != declared:
                raise SeoulBookstoreSnapshotError(
                    f"{BOOKSTORE_SERVICE} 순회 중 총계가 {declared}건에서 {total}건으로 바뀌었습니다"
                )
            if not page.items:
                if declared == 0:
                    return
                raise SeoulBookstoreSnapshotError(
                    f"{BOOKSTORE_SERVICE} 순회가 총계 {declared}건 중 {received}건에서 "
                    "빈 페이지를 받았습니다"
                )
            received += len(page.items)
            if received > declared:
                raise SeoulBookstoreSnapshotError(
                    f"{BOOKSTORE_SERVICE} 받은 행 {received}건이 총계 {declared}건을 넘습니다"
                )
            yield page
            if received == declared:
                return

    async def citydata(
        self,
        area_name: str,
        *,
        response_format: str = "json",
    ) -> SeoulApiResult[CityData]:
        """`OA-21285` 장소 하나의 서울 실시간 도시데이터를 조회한다."""

        response_format = _normalize_response_format(
            response_format, allowed={"json", "xml"}, service="citydata"
        )

        if (
            self.config.api_key is not None
            and self.config.api_key.get_secret_value() == "sample"
        ):
            raise SeoulConfigurationError(
                "sample 일반 키는 citydata의 요청 장소를 보장하지 않으므로 사용할 수 없습니다"
            )

        return await self._query(
            source_id="OA-21285",
            service="citydata",
            parser=parse_citydata,
            api="general",
            response_format=response_format,
            start_index=1,
            end_index=5,
            filter_value=area_name,
        )

    async def _query(
        self,
        *,
        source_id: str,
        service: str,
        parser: Callable[..., tuple[ParsedEnvelope, tuple[T, ...]]],
        api: str,
        max_items: int | None = None,
        **request_kwargs: Any,
    ) -> SeoulApiResult[T]:
        """transport 오류와 HTTP 200 application-level 일시 오류를 함께 처리한다."""

        response: TransportResponse | None = None
        retry_budget = RetryBudget(self.config.max_retries)
        while True:
            response = await self.transport.request(
                service=service,
                api=api,
                retry_budget=retry_budget,
                **request_kwargs,
            )
            recursion_error = False
            try:
                payload = redact_value(
                    parse_payload(response.content, content_type=response.content_type),
                    self._secret_values(),
                )
                effective_max_items = max_items
                if effective_max_items is None:
                    effective_max_items = _paginated_response_limit(
                        api=api, request_kwargs=request_kwargs
                    )
                envelope, items = parser(
                    payload,
                    max_items=effective_max_items,
                    schema_drift=self.config.schema_drift,
                )
            except RecursionError:
                recursion_error = True
            except SeoulParseError:
                # Do not retain a raw response object in traceback frame locals.
                response = None
                payload = {}
                raise
            except SeoulUpstreamError as exc:
                exc.request = dict(response.request)
                quota_error = is_upstream_quota_error(exc.code, exc.message)
                if quota_error:
                    self.transport.mark_cooldown(
                        api=api,
                        service=service,
                        delay_seconds=self.config.upstream_quota_cooldown_seconds,
                    )
                if quota_error or not exc.retryable:
                    response = None
                    payload = {}
                    raise
                retry_attempt = retry_budget.used
                if not retry_budget.consume():
                    response = None
                    payload = {}
                    raise
                response = None
                payload = {}
                delay = min(
                    self.config.retry_backoff_seconds * (2**retry_attempt),
                    self.config.retry_backoff_max_seconds,
                )
                if delay > 0:
                    await asyncio.sleep(delay)
                continue
            if recursion_error:
                response = None
                payload = {}
                raise SeoulParseError(
                    f"{service} 응답이 허용된 중첩 깊이를 초과했습니다"
                )
            assert response is not None
            return _result(source_id, service, response, envelope, items)

    def _secret_values(self) -> tuple[str, ...]:
        """redaction 동안에만 평문 키를 만들고 객체 속성에는 보관하지 않는다."""

        return tuple(
            secret.get_secret_value()
            for secret in (self.config.api_key, self.config.subway_key)
            if secret is not None
        )


def _result(
    source_id: str,
    service: str,
    response: Any,
    envelope: Any,
    items: tuple[T, ...],
) -> SeoulApiResult[T]:
    return SeoulApiResult(
        source_id=source_id,
        service=service,
        items=items,
        list_total_count=envelope.list_total_count,
        result_code=envelope.result_code,
        result_message=envelope.result_message,
        fetched_at=response.fetched_at,
        request=response.request,
        raw_payload=envelope.payload,
    )


def _normalize_response_format(value: str, *, allowed: set[str], service: str) -> str:
    normalized = value.strip().lower()
    if normalized not in allowed:
        allowed_text = ", ".join(sorted(allowed))
        raise SeoulConfigurationError(
            f"{service} response_format은 {allowed_text} 중 하나여야 합니다"
        )
    return normalized


def _paginated_response_limit(
    *, api: str, request_kwargs: Mapping[str, Any]
) -> int | None:
    """페이지 계약보다 큰 upstream row 응답을 typed 변환 전에 차단한다."""

    if request_kwargs.get("include_pagination", True) is False:
        return None
    start_index = request_kwargs.get("start_index")
    end_index = request_kwargs.get("end_index")
    if not isinstance(start_index, int) or not isinstance(end_index, int):
        return None
    return end_index - start_index + (1 if api == "general" else 0)
