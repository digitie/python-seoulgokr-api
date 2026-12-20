"""적대적 리뷰 P0/P1/P2 결함 회귀 테스트."""

from __future__ import annotations

import httpx
import pytest

from seoulgokr import SeoulHttpError, SeoulOpenDataClient, SeoulOpenDataConfig
from seoulgokr.parsers.common import _int_or_none, float_value
from seoulgokr.transport import AsyncSeoulTransport


@pytest.mark.asyncio
async def test_decoding_error_raises_sanitized_http_error_without_key_leak() -> None:
    secret_key = "SUPER_SECRET_DECODING_KEY_999"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("malformed gzip stream", request=request)

    config = SeoulOpenDataConfig(
        api_key=secret_key,
        allow_insecure_http=True,
        max_retries=0,
    )
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client,
        SeoulOpenDataClient(config=config, http_client=http_client) as client,
    ):
        with pytest.raises(SeoulHttpError) as exc_info:
            await client.parking_lots("강남", start_index=1, end_index=5)

    exc = exc_info.value
    assert exc.status_code == 0
    assert exc.__context__ is None
    assert secret_key not in str(exc)
    assert exc.request is not None
    assert secret_key not in str(exc.request)


@pytest.mark.asyncio
async def test_too_many_redirects_raises_sanitized_http_error_without_key_leak() -> None:
    secret_key = "SUPER_SECRET_REDIRECT_KEY_888"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TooManyRedirects("redirect loop", request=request)

    config = SeoulOpenDataConfig(
        api_key=secret_key,
        allow_insecure_http=True,
        max_retries=0,
    )
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client,
        SeoulOpenDataClient(config=config, http_client=http_client) as client,
    ):
        with pytest.raises(SeoulHttpError) as exc_info:
            await client.parking_lots("강남", start_index=1, end_index=5)

    exc = exc_info.value
    assert exc.status_code == 0
    assert exc.__context__ is None
    assert secret_key not in str(exc)
    assert exc.request is not None
    assert secret_key not in str(exc.request)


@pytest.mark.asyncio
@pytest.mark.parametrize(("dot_segment", "encoded"), [("..", "%2E%2E"), (".", "%2E")])
async def test_dot_segment_filter_value_is_percent_encoded(
    dot_segment: str, encoded: str
) -> None:
    seen_raw_paths: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_raw_paths.append(request.url.raw_path)
        return httpx.Response(
            200,
            json={
                "GetParkInfo": {
                    "list_total_count": 0,
                    "RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."},
                    "row": [],
                }
            },
        )

    config = SeoulOpenDataConfig(
        api_key="sample",
        allow_insecure_http=True,
        max_retries=0,
    )
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client,
        SeoulOpenDataClient(config=config, http_client=http_client) as client,
    ):
        await client.parking_lots(dot_segment, start_index=1, end_index=5)

    assert len(seen_raw_paths) == 1
    assert seen_raw_paths[0].endswith(f"/1/5/{encoded}".encode("ascii"))


def test_non_finite_numeric_values_return_none() -> None:
    for raw in ("inf", "-inf", "Infinity", "-Infinity", "nan", "NaN", float("inf"), float("nan")):
        assert _int_or_none(raw) is None
        assert float_value({"val": raw}, "val") is None


@pytest.mark.asyncio
async def test_client_aclose_closes_owned_transport_only() -> None:
    closed_owned = False
    closed_external = False

    config = SeoulOpenDataConfig(api_key="sample", allow_insecure_http=True)

    # Owned transport
    client = SeoulOpenDataClient(config=config)
    original_aclose = client.transport.aclose

    async def spy_owned_aclose() -> None:
        nonlocal closed_owned
        closed_owned = True
        await original_aclose()

    client.transport.aclose = spy_owned_aclose  # type: ignore[method-assign]
    await client.aclose()
    assert closed_owned is True

    # External transport
    external_transport = AsyncSeoulTransport(config)

    async def spy_external_aclose() -> None:
        nonlocal closed_external
        closed_external = True

    external_transport.aclose = spy_external_aclose  # type: ignore[method-assign]
    external_client = SeoulOpenDataClient(transport=external_transport)
    await external_client.aclose()
    assert closed_external is False


@pytest.mark.asyncio
async def test_transient_upstream_retry_uses_transport_sleep() -> None:
    attempts = 0
    sleep_calls: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                200,
                json={"RESULT": {"CODE": "ERROR-500", "MESSAGE": "서버 오류"}},
            )
        return httpx.Response(
            200,
            json={
                "GetParkInfo": {
                    "list_total_count": 0,
                    "RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."},
                    "row": [],
                }
            },
        )

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)

    config = SeoulOpenDataConfig(
        api_key="sample",
        allow_insecure_http=True,
        max_retries=1,
        retry_backoff_seconds=0.1,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        transport = AsyncSeoulTransport(config, http_client=http_client, sleep=fake_sleep)
        client = SeoulOpenDataClient(transport=transport)
        result = await client.parking_lots("강남", start_index=1, end_index=5)

    assert attempts == 2
    assert len(sleep_calls) == 1
    assert sleep_calls[0] >= 0.1
    assert result.items == ()
