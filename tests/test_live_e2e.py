"""서울 열린데이터광장 실시간 HTTP E2E 테스트.

기본 pytest 실행에서는 ``-m 'not live'``로 제외되며,
``pytest -m live -v``로 명시 실행한다.
"""

from __future__ import annotations

import os

import pytest

from seoulgokr import SeoulOpenDataClient, SeoulOpenDataConfig

pytestmark = pytest.mark.live


def _live_sample_config() -> SeoulOpenDataConfig:
    return SeoulOpenDataConfig(
        api_key="sample",
        subway_api_key="sample",
        allow_insecure_http=True,
    )


def _live_keyed_config_or_skip(*, require_subway: bool = False) -> SeoulOpenDataConfig:
    api_key = (
        os.environ.get("SEOUL_OPEN_DATA_API_KEY")
        or os.environ.get("KOR_TRAVEL_MAP_API_SEOULGOKR_SERVICE_KEY")
        or ""
    ).strip()
    subway_key = (
        os.environ.get("SEOUL_SUBWAY_API_KEY")
        or os.environ.get("KOR_TRAVEL_MAP_API_SEOUL_SUBWAY_SERVICE_KEY")
        or api_key
    ).strip()
    target = subway_key if require_subway else api_key
    if not target or target.lower() == "sample":
        pytest.skip("실제 서울 열린데이터광장 API 키가 환경변수에 설정되지 않았습니다")
    return SeoulOpenDataConfig(
        api_key=api_key or None,
        subway_api_key=subway_key or None,
        allow_insecure_http=True,
        allow_all_station_arrivals=True,
    )


@pytest.mark.asyncio
async def test_live_sample_traffic_info() -> None:
    async with SeoulOpenDataClient(config=_live_sample_config()) as client:
        result = await client.traffic_info("1220003800", start_index=1, end_index=5)
    assert result.source_id == "OA-13291"
    assert result.service == "TrafficInfo"


@pytest.mark.asyncio
async def test_live_sample_subway_arrivals() -> None:
    async with SeoulOpenDataClient(config=_live_sample_config()) as client:
        result = await client.subway_arrivals("서울", start_index=0, end_index=5)
    assert result.source_id == "OA-12764"
    assert result.service == "realtimeStationArrival"


@pytest.mark.asyncio
async def test_live_sample_subway_positions() -> None:
    async with SeoulOpenDataClient(config=_live_sample_config()) as client:
        result = await client.subway_positions("2호선", start_index=0, end_index=5)
    assert result.source_id == "OA-12601"
    assert result.service == "realtimePosition"


@pytest.mark.asyncio
async def test_live_sample_parking_realtime() -> None:
    async with SeoulOpenDataClient(config=_live_sample_config()) as client:
        result = await client.parking_realtime("강남", start_index=1, end_index=5)
    assert result.source_id == "OA-21709"
    assert result.service == "GetParkingInfo"


@pytest.mark.asyncio
async def test_live_sample_parking_lots() -> None:
    async with SeoulOpenDataClient(config=_live_sample_config()) as client:
        result = await client.parking_lots("강남", start_index=1, end_index=5)
    assert result.source_id == "OA-13122"
    assert result.service == "GetParkInfo"


@pytest.mark.asyncio
async def test_live_sample_bookstores() -> None:
    async with SeoulOpenDataClient(config=_live_sample_config()) as client:
        result = await client.bookstores(start_index=1, end_index=5)
    assert result.source_id == "OA-21062"
    assert result.service == "TbSlibBookstoreInfo"


@pytest.mark.asyncio
async def test_live_keyed_subway_arrivals_all() -> None:
    config = _live_keyed_config_or_skip(require_subway=True)
    async with SeoulOpenDataClient(config=config) as client:
        result = await client.subway_arrivals_all(start_index=0, end_index=5)
    assert result.source_id == "OA-15799"
    assert result.service == "realtimeStationArrival/ALL"


@pytest.mark.asyncio
async def test_live_keyed_citydata() -> None:
    config = _live_keyed_config_or_skip()
    async with SeoulOpenDataClient(config=config) as client:
        result = await client.citydata("광화문·덕수궁")
    assert result.source_id == "OA-21285"
    assert result.service == "citydata"


@pytest.mark.asyncio
async def test_live_keyed_iter_bookstore_pages() -> None:
    config = _live_keyed_config_or_skip()
    async with SeoulOpenDataClient(config=config) as client:
        pages = 0
        async for page in client.iter_bookstore_pages(page_size=50):
            pages += 1
            assert page.source_id == "OA-21062"
            if pages >= 1:
                break
    assert pages == 1
