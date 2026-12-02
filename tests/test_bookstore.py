"""서울 책방(OA-21062, ``TbSlibBookstoreInfo``) — 엄격 파싱과 전량 순회."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from seoulgokr import (
    SeoulBookstore,
    SeoulBookstoreSchemaError,
    SeoulBookstoreSnapshotError,
    SeoulOpenDataClient,
    SeoulOpenDataConfig,
)
from seoulgokr.errors import (
    SeoulConfigurationError,
    SeoulParseError,
    SeoulUpstreamError,
)

_FIXTURES = Path(__file__).parent / "fixtures" / "bookstore"
_SERVICE = "TbSlibBookstoreInfo"


def _live_row() -> dict[str, Any]:
    return json.loads((_FIXTURES / "live_row_2026-09-19.json").read_text(encoding="utf-8"))


def _past_the_end() -> dict[str, Any]:
    return json.loads(
        (_FIXTURES / "past_the_end_info_200.json").read_text(encoding="utf-8")
    )


def _row(seq: int) -> dict[str, Any]:
    row = _live_row()
    row["STORE_SEQ_NO"] = float(seq)
    return row


def _page(rows: list[dict[str, Any]], total: int) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            _SERVICE: {
                "list_total_count": total,
                "RESULT": {"CODE": "INFO-000", "MESSAGE": "정상 처리되었습니다"},
                "row": rows,
            }
        },
    )


class _Upstream:
    """응답을 순서대로 주고 요청 경로를 모은다."""

    def __init__(self, responses: list[httpx.Response]) -> None:
        self.responses = list(responses)
        self.paths: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        return self.responses.pop(0)


async def _pages(
    config: SeoulOpenDataConfig, upstream: _Upstream, **kwargs: Any
) -> list[Any]:
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http_client,
        SeoulOpenDataClient(config=config, http_client=http_client) as client,
    ):
        return [page async for page in client.iter_bookstore_pages(**kwargs)]


async def _one_page(
    config: SeoulOpenDataConfig, response: httpx.Response, **kwargs: Any
) -> Any:
    upstream = _Upstream([response])
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http_client,
        SeoulOpenDataClient(config=config, http_client=http_client) as client,
    ):
        return await client.bookstores(**kwargs)


@pytest.mark.asyncio
async def test_live_row_is_typed_and_raw_is_kept_byte_for_byte(config):
    upstream = _Upstream([_page([_live_row()], 1)])
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http_client,
        SeoulOpenDataClient(config=config, http_client=http_client) as client,
    ):
        result = await client.bookstores()

    assert upstream.paths == [f"/unit-fixture-key/json/{_SERVICE}/1/1000/"]
    assert result.source_id == "OA-21062"
    assert result.service == _SERVICE
    assert result.list_total_count == 1
    [store] = result.items
    assert isinstance(store, SeoulBookstore)
    assert store.store_seq_no == 2283
    assert store.store_name == "1984"
    assert store.district_name == "마포구"
    assert store.address == "마포구 동교로 194 혜원빌딩"
    assert store.store_type_name == "새책방"
    assert store.homepage_url is None  # 빈 문자열은 원천 값이다 — 열 누락이 아니다
    # XCNTS가 위도, YDNTS가 경도다(이름과 반대).
    assert store.latitude == pytest.approx(37.5573847248586)
    assert store.longitude == pytest.approx(126.922886096614)
    # 소비자가 raw로 자연키를 만든다 — JSON number와 꼬리 공백까지 그대로여야 한다.
    assert dict(store.raw) == _live_row()
    assert isinstance(store.raw["STORE_SEQ_NO"], float)
    assert "unit-fixture-key" not in result.request["url"]


@pytest.mark.asyncio
async def test_a_field_missing_in_one_row_is_drift_not_none(config):
    broken = _row(2)
    del broken["TEL_NO"]

    with pytest.raises(SeoulBookstoreSchemaError) as error:
        await _one_page(config, _page([_row(1), broken, _row(3)], 3))

    assert error.value.missing_fields == ("TEL_NO",)
    assert error.value.affected_rows == 1
    assert error.value.total_rows == 3
    assert "TEL_NO" in str(error.value)
    # SeoulParseError 하위형이라 기존 parse 실패 처리에 그대로 걸린다.
    assert isinstance(error.value, SeoulParseError)


@pytest.mark.asyncio
async def test_a_renamed_column_is_reported_across_all_rows(config):
    rows = []
    for seq in (1, 2):
        row = _row(seq)
        row["XCNTS_LAT"] = row.pop("XCNTS")
        row["store_name"] = row.pop("STORE_NAME")  # 대소문자만 바뀌어도 drift다
        rows.append(row)

    with pytest.raises(SeoulBookstoreSchemaError) as error:
        await _one_page(config, _page(rows, 2))

    assert error.value.missing_fields == ("STORE_NAME", "XCNTS")
    assert error.value.affected_rows == 2


@pytest.mark.asyncio
async def test_missing_list_total_count_is_drift(config):
    response = httpx.Response(
        200,
        json={_SERVICE: {"RESULT": {"CODE": "INFO-000"}, "row": [_live_row()]}},
    )

    with pytest.raises(SeoulBookstoreSchemaError) as error:
        await _one_page(config, response)

    assert error.value.missing_fields == ("list_total_count",)


@pytest.mark.asyncio
async def test_an_added_column_is_kept_in_raw(config):
    row = _live_row()
    row["NEW_COLUMN"] = "x"

    result = await _one_page(config, _page([row], 1))

    assert result.items[0].raw["NEW_COLUMN"] == "x"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("STORE_SEQ_NO", 2283.5),
        ("STORE_SEQ_NO", None),
        ("STORE_SEQ_NO", True),
        ("XCNTS", "북위 37도"),
        ("YDNTS", "nan"),
        ("STORE_NAME", {"nested": "x"}),
    ],
)
async def test_values_of_the_wrong_type_are_parse_errors(config, field, value):
    row = _live_row()
    row[field] = value

    with pytest.raises(SeoulParseError):
        await _one_page(config, _page([row], 1))


@pytest.mark.asyncio
async def test_empty_coordinates_are_none(config):
    row = _live_row()
    row["XCNTS"] = ""
    row["YDNTS"] = " "

    result = await _one_page(config, _page([row], 1))

    assert result.items[0].latitude is None
    assert result.items[0].longitude is None


@pytest.mark.asyncio
async def test_xml_single_row_is_parsed(config):
    fields = "".join(
        f"<{key}>{'' if key == 'STORE_SEQ_NO' else value}</{key}>"
        for key, value in _live_row().items()
    ).replace("<STORE_SEQ_NO></STORE_SEQ_NO>", "<STORE_SEQ_NO>2283</STORE_SEQ_NO>")
    response = httpx.Response(
        200,
        headers={"content-type": "text/xml;charset=utf-8"},
        content=(
            f"<{_SERVICE}><list_total_count>1</list_total_count>"
            "<RESULT><CODE>INFO-000</CODE><MESSAGE>정상 처리되었습니다</MESSAGE></RESULT>"
            f"<row>{fields}</row></{_SERVICE}>"
        ).encode(),
    )

    result = await _one_page(config, response, response_format="xml")

    assert result.items[0].store_seq_no == 2283
    assert result.items[0].latitude == pytest.approx(37.5573847248586)


@pytest.mark.asyncio
async def test_pages_advance_by_received_rows_and_stop_at_the_total(config):
    total = 1005
    upstream = _Upstream(
        [
            _page([_row(seq) for seq in range(1, 1001)], total),
            _page([_row(seq) for seq in range(1001, 1006)], total),
        ]
    )

    pages = await _pages(config, upstream)

    assert [len(page.items) for page in pages] == [1000, 5]
    assert upstream.paths == [
        f"/unit-fixture-key/json/{_SERVICE}/1/1000/",
        f"/unit-fixture-key/json/{_SERVICE}/1001/2000/",
    ]


@pytest.mark.asyncio
async def test_a_short_page_moves_the_window_by_what_arrived(config):
    upstream = _Upstream([_page([_row(1), _row(2)], 3), _page([_row(3)], 3)])

    pages = await _pages(config, upstream, page_size=3)

    assert sum(len(page.items) for page in pages) == 3
    assert upstream.paths[1] == f"/unit-fixture-key/json/{_SERVICE}/3/5/"


@pytest.mark.asyncio
async def test_a_first_request_with_no_data_ends_without_pages(config):
    upstream = _Upstream([httpx.Response(200, json=_past_the_end())])

    assert await _pages(config, upstream) == []


@pytest.mark.asyncio
async def test_a_zero_total_ends_without_pages(config):
    upstream = _Upstream([_page([], 0)])

    assert await _pages(config, upstream) == []


@pytest.mark.asyncio
async def test_no_data_before_the_total_is_an_incomplete_snapshot(config):
    upstream = _Upstream(
        [_page([_row(1), _row(2)], 5), httpx.Response(200, json=_past_the_end())]
    )

    with pytest.raises(SeoulBookstoreSnapshotError, match="INFO-200"):
        await _pages(config, upstream, page_size=2)


@pytest.mark.asyncio
async def test_an_empty_page_before_the_total_is_an_incomplete_snapshot(config):
    upstream = _Upstream([_page([_row(1), _row(2)], 5), _page([], 5)])

    # 순회가 잡든(SeoulBookstoreSnapshotError) 공통 envelope 검사가 먼저 잡든("건수는 양수인데
    # row 없음") 둘 다 SeoulParseError 계열이다 — 어느 쪽이든 빈 결과로 끝나면 안 된다.
    with pytest.raises(SeoulParseError):
        await _pages(config, upstream, page_size=2)


@pytest.mark.asyncio
async def test_a_total_that_changes_mid_walk_is_rejected(config):
    upstream = _Upstream([_page([_row(1), _row(2)], 4), _page([_row(3), _row(4)], 5)])

    with pytest.raises(SeoulBookstoreSnapshotError, match="바뀌었습니다"):
        await _pages(config, upstream, page_size=2)


@pytest.mark.asyncio
async def test_more_rows_than_declared_are_rejected(config):
    upstream = _Upstream([_page([_row(1), _row(2)], 1)])

    with pytest.raises(SeoulBookstoreSnapshotError, match="넘습니다"):
        await _pages(config, upstream)


@pytest.mark.asyncio
async def test_a_declared_total_over_the_ceiling_is_rejected(config):
    upstream = _Upstream([_page([_row(1)], 10**9)])

    with pytest.raises(SeoulBookstoreSnapshotError, match="상한"):
        await _pages(config, upstream)


@pytest.mark.asyncio
@pytest.mark.parametrize("page_size", [0, 1001])
async def test_page_size_outside_the_upstream_contract_is_rejected(config, page_size):
    with pytest.raises(SeoulConfigurationError):
        await _pages(config, _Upstream([]), page_size=page_size)


@pytest.mark.asyncio
async def test_an_error_code_in_a_200_body_is_not_empty(config):
    upstream = _Upstream(
        [httpx.Response(200, json={"RESULT": {"CODE": "ERROR-310", "MESSAGE": "x"}})]
    )

    with pytest.raises(SeoulUpstreamError) as error:
        await _pages(config, upstream)

    assert error.value.code == "ERROR-310"
    assert error.value.retryable is False


@pytest.mark.asyncio
async def test_an_auth_failure_in_xml_for_a_json_request_is_an_error(config):
    upstream = _Upstream(
        [
            httpx.Response(
                200,
                headers={"content-type": "text/xml;charset=utf-8"},
                content=b"<RESULT><CODE>INFO-100</CODE></RESULT>",
            )
        ]
    )

    with pytest.raises(SeoulUpstreamError) as error:
        await _pages(config, upstream)

    assert error.value.code == "INFO-100"
    assert "unit-fixture-key" not in str(error.value)
    assert "unit-fixture-key" not in repr(error.value.request)


def test_the_parser_accepts_the_shared_schema_drift_keyword_but_stays_strict():
    """``_query``는 모든 파서에 ``schema_drift``를 넘긴다 — 경고 모드에서도 열 누락은 거절한다."""

    from seoulgokr.parsers.bookstore import parse_bookstores

    row = _live_row()
    del row["SNS"]
    payload = {
        _SERVICE: {"list_total_count": 1, "RESULT": {"CODE": "INFO-000"}, "row": [row]}
    }

    with pytest.raises(SeoulBookstoreSchemaError):
        parse_bookstores(payload, max_items=1, schema_drift="warn")


@pytest.mark.asyncio
async def test_a_daily_quota_error_is_marked_quota_and_not_retryable(config):
    """``ERROR-337``(일일 한도)은 ``failure_kind="quota"`` — 소비자가 같은 날 재시도를 끈다."""

    upstream = _Upstream(
        [httpx.Response(200, json={"RESULT": {"CODE": "ERROR-337", "MESSAGE": "x"}})]
    )

    with pytest.raises(SeoulUpstreamError) as error:
        await _pages(config, upstream)

    assert error.value.failure_kind == "quota"
    assert error.value.retryable is False
    assert len(upstream.paths) == 1


@pytest.mark.asyncio
async def test_a_non_quota_upstream_error_has_no_failure_kind(config):
    upstream = _Upstream(
        [httpx.Response(200, json={"RESULT": {"CODE": "ERROR-310", "MESSAGE": "x"}})]
    )

    with pytest.raises(SeoulUpstreamError) as error:
        await _pages(config, upstream)

    assert error.value.failure_kind is None


@pytest.mark.asyncio
async def test_bookstore_drift_is_a_schema_drift_error_and_is_logged(config, caplog):
    """범용 drift 오류 계층 안에 있고, 범용 감지와 같은 logger에 남는다(값 없이)."""

    import logging
    import pickle

    from seoulgokr import SeoulSchemaDriftError

    rows = []
    for seq in (1, 2):
        row = _row(seq)
        row["ADDRESS"] = row.pop("ADRES")
        rows.append(row)

    with (
        caplog.at_level(logging.WARNING, logger="seoulgokr"),
        pytest.raises(SeoulBookstoreSchemaError) as error,
    ):
        await _one_page(config, _page(rows, 2))

    assert isinstance(error.value, SeoulSchemaDriftError)
    assert error.value.missing == {"ADRES": ("ADRES",)}
    assert error.value.unknown_keys == ("ADDRESS",)
    assert "(2/2행)" in str(error.value)
    assert any("ADRES" in record.getMessage() for record in caplog.records)
    assert "동교로" not in caplog.text  # 값은 싣지 않는다

    restored = pickle.loads(pickle.dumps(error.value))
    assert type(restored) is SeoulBookstoreSchemaError
    assert restored.missing_fields == ("ADRES",)
    assert str(restored) == str(error.value)


@pytest.mark.asyncio
async def test_warn_mode_still_rejects_bookstore_drift(caplog):
    """client 설정이 ``schema_drift="warn"``이어도 책방은 열 누락을 거절한다."""

    warn_config = SeoulOpenDataConfig(
        api_key="unit-fixture-key",
        general_min_interval_seconds=0,
        max_retries=0,
        allow_insecure_http=True,
        schema_drift="warn",
    )
    row = _live_row()
    del row["SNS"]

    with pytest.raises(SeoulBookstoreSchemaError):
        await _one_page(warn_config, _page([row], 1))
