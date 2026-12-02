"""원천 응답 형식 변경(schema drift) 감지 — 키 부재와 값 비어 있음을 구분한다."""

from __future__ import annotations

import copy
import logging
import pickle
import warnings
from typing import Any

import httpx
import pytest
from _samples import arrival_row, load_bytes, load_json

from seoulgokr import (
    SeoulOpenDataClient,
    SeoulParseError,
    SeoulSchemaDriftError,
    SeoulSchemaDriftWarning,
)
from seoulgokr.parsers import (
    parse_citydata,
    parse_parking_lots,
    parse_parking_realtime,
    parse_payload,
    parse_subway_arrivals,
    parse_subway_positions,
    parse_traffic_info,
)


def test_live_samples_match_every_alias_table() -> None:
    """2026-12-02 실제 응답 6종이 현재 alias 표로 형식 변경 없이 읽힌다."""

    _, traffic = parse_traffic_info(
        parse_payload(load_bytes("traffic.xml"), content_type="application/xml")
    )
    _, arrivals = parse_subway_arrivals(load_json("arrivals.json"))
    _, positions = parse_subway_positions(load_json("positions.json"))
    _, realtime = parse_parking_realtime(load_json("parking_rt.json"))
    _, lots = parse_parking_lots(load_json("parking_lots.json"))
    _, citydata = parse_citydata(load_json("citydata.json"))

    assert traffic[0].process_speed_kph is not None
    assert all(item.station_id and item.received_at for item in arrivals)
    assert all(item.train_no and item.express is not None for item in positions)
    assert all(item.current_vehicle_count is not None for item in realtime)
    assert all(item.weekday_open_time for item in lots)
    assert citydata[0].area_code and citydata[0].area_congestion_level


def test_realtime_parking_has_no_coordinates_in_the_live_response() -> None:
    """OA-21709 실시간 응답은 좌표 키가 없다 — 검사에서 뺐고 값은 None이다."""

    payload = load_json("parking_rt.json")
    keys = {key for row in payload["GetParkingInfo"]["row"] for key in row}

    _, items = parse_parking_realtime(payload)

    assert not keys & {"LAT", "LNG", "lat", "lng"}
    assert all(item.latitude is None and item.longitude is None for item in items)


def test_renamed_key_on_every_row_raises_without_values() -> None:
    payload = load_json("parking_rt.json")
    for row in payload["GetParkingInfo"]["row"]:
        row["NOW_PRK_VHCL_CNT_V2"] = row.pop("NOW_PRK_VHCL_CNT")

    with pytest.raises(SeoulSchemaDriftError) as caught:
        parse_parking_realtime(payload)

    error = caught.value
    assert isinstance(error, SeoulParseError)
    assert error.service == "GetParkingInfo"
    assert error.missing == {"current_vehicle_count": ("NOW_PRK_VHCL_CNT",)}
    # 사라진 이름과 닮은 새 키가 맨 앞에 온다.
    assert error.unknown_keys[0] == "NOW_PRK_VHCL_CNT_V2"
    assert len(error.unknown_keys) <= 10
    # 값(주차장 이름·주소)은 메시지에 싣지 않는다.
    assert "세종로" not in str(error)


def test_key_missing_on_some_rows_is_a_sparse_field() -> None:
    payload = load_json("positions.json")
    del payload["realtimePositionList"][0]["statnTnm"]

    _, items = parse_subway_positions(payload)

    assert items[0].destination_name is None
    assert items[1].destination_name is not None


def test_present_key_with_empty_value_is_normal() -> None:
    payload = load_json("arrivals.json")
    for row in payload["realtimeArrivalList"]:
        row["trainLineNm"] = ""
        row["subwayNm"] = None

    _, items = parse_subway_arrivals(payload)

    assert all(item.train_line_name is None for item in items)


def test_alias_match_ignores_case_and_underscores() -> None:
    payload = load_json("parking_lots.json")
    for row in payload["GetParkInfo"]["row"]:
        row["last_data_sync_tm"] = row.pop("LAST_DATA_SYNC_TM")

    _, items = parse_parking_lots(payload)

    assert items[0].last_data_sync_time is not None


def test_citydata_area_code_rename_is_detected() -> None:
    payload = load_json("citydata.json")
    payload["CITYDATA"]["AREA_CODE"] = payload["CITYDATA"].pop("AREA_CD")
    # 장소 코드는 LIVE_PPLTN_STTS 항목에도 있다(파서가 두 mapping을 합쳐 본다).
    for row in payload["CITYDATA"]["LIVE_PPLTN_STTS"]:
        row["AREA_CODE"] = row.pop("AREA_CD")

    with pytest.raises(SeoulSchemaDriftError, match="area_code"):
        parse_citydata(payload)


def test_citydata_congestion_rename_is_detected_when_live_block_exists() -> None:
    payload = load_json("citydata.json")
    for row in payload["CITYDATA"]["LIVE_PPLTN_STTS"]:
        row["AREA_CONGEST_LEVEL"] = row.pop("AREA_CONGEST_LVL")

    with pytest.raises(SeoulSchemaDriftError, match="area_congestion_level"):
        parse_citydata(payload)


@pytest.mark.parametrize("live_block", ["absent", [], {}])
def test_citydata_without_live_population_block_is_not_drift(live_block: object) -> None:
    """실측 형태 그대로에서 LIVE_PPLTN_STTS만 빼거나 비운다 — 혼잡도는 선택 필드다."""

    payload = load_json("citydata.json")
    if live_block == "absent":
        del payload["CITYDATA"]["LIVE_PPLTN_STTS"]
    else:
        payload["CITYDATA"]["LIVE_PPLTN_STTS"] = live_block

    _, items = parse_citydata(payload)

    assert items[0].area_code
    assert items[0].area_congestion_level is None


def test_one_row_traffic_without_speed_keys_is_not_drift() -> None:
    """행 1개 응답에서 "모든 행에 없다"는 "이 행에 없다"와 같다 — 값 키는 보지 않는다."""

    content = (
        "<TrafficInfo><list_total_count>1</list_total_count>"
        "<RESULT><CODE>INFO-000</CODE><MESSAGE>정상</MESSAGE></RESULT>"
        "<row><link_id>1220003800</link_id></row></TrafficInfo>"
    ).encode()

    _, items = parse_traffic_info(parse_payload(content, content_type="application/xml"))

    assert items[0].process_speed_kph is None


def test_three_row_traffic_without_speed_keys_is_drift() -> None:
    rows = "".join(
        f"<row><link_id>12200038{index:02d}</link_id></row>" for index in range(3)
    )
    content = (
        "<TrafficInfo><list_total_count>3</list_total_count>"
        "<RESULT><CODE>INFO-000</CODE><MESSAGE>정상</MESSAGE></RESULT>"
        f"{rows}</TrafficInfo>"
    ).encode()

    with pytest.raises(SeoulSchemaDriftError, match="process_speed_kph"):
        parse_traffic_info(parse_payload(content, content_type="application/xml"))


def test_every_drift_is_logged_not_only_warned_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    payload = load_json("parking_lots.json")
    for row in payload["GetParkInfo"]["row"]:
        row.pop("TPKCT")

    with caplog.at_level(logging.WARNING, logger="seoulgokr"), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for _ in range(2):
            parse_parking_lots(copy.deepcopy(payload), schema_drift="warn")

    records = [r for r in caplog.records if r.name == "seoulgokr" and "capacity" in r.message]
    assert len(records) == 2
    assert "세종로" not in records[0].message


def test_warn_mode_keeps_rows_and_warns() -> None:
    payload = load_json("parking_lots.json")
    for row in payload["GetParkInfo"]["row"]:
        row.pop("TPKCT")

    with pytest.warns(SeoulSchemaDriftWarning, match="capacity"):
        _, items = parse_parking_lots(payload, schema_drift="warn")

    assert items and all(item.capacity is None for item in items)


def test_drift_error_survives_pickle() -> None:
    error = SeoulSchemaDriftError("TrafficInfo", {"link_id": ("link_id",)}, ("LINK",))

    restored = pickle.loads(pickle.dumps(error))

    assert restored.missing == error.missing
    assert restored.unknown_keys == ("LINK",)
    assert str(restored) == str(error)


def test_positive_total_without_rows_is_not_an_empty_result() -> None:
    payload = load_json("parking_lots.json")
    payload["GetParkInfo"]["rows_v2"] = payload["GetParkInfo"].pop("row")

    with pytest.raises(SeoulParseError, match="row를 찾지 못했습니다"):
        parse_parking_lots(payload)


@pytest.mark.parametrize(
    ("direct", "expected"), [("0", False), ("1", True), ("7", True), ("9", None)]
)
def test_express_flag_maps_only_known_codes(direct: str, expected: bool | None) -> None:
    payload = load_json("positions.json")
    payload["realtimePositionList"][0]["directAt"] = direct

    _, items = parse_subway_positions(payload)

    assert items[0].express is expected


@pytest.mark.asyncio
async def test_client_raises_by_default_and_config_can_warn(config: Any) -> None:
    drifted = copy.deepcopy(load_json("arrivals.json"))
    for row in drifted["realtimeArrivalList"]:
        row["arrivalSeconds"] = row.pop("barvlDt")

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=drifted)

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client,
        SeoulOpenDataClient(config=config, http_client=http_client) as client,
    ):
        with pytest.raises(SeoulSchemaDriftError, match="arrival_seconds"):
            await client.subway_arrivals("서울")

    warn_config = config.model_copy(update={"schema_drift": "warn"})
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client,
        SeoulOpenDataClient(config=warn_config, http_client=http_client) as client,
    ):
        with pytest.warns(SeoulSchemaDriftWarning):
            result = await client.subway_arrivals("서울")

    assert result.items and result.items[0].arrival_seconds is None


def test_arrival_helper_row_passes_the_guard() -> None:
    _, items = parse_subway_arrivals(
        {
            "errorMessage": {"code": "INFO-000", "message": "정상", "total": 1},
            "realtimeArrivalList": [arrival_row("서울")],
        }
    )

    assert items[0].station_name == "서울"


def test_zero_coordinates_in_live_parking_lots_are_missing_not_a_point() -> None:
    """2026-12-02 GetParkInfo 표본은 좌표 자리에 0.0을 싣는다 — 좌표가 아니라 결측이다."""

    payload = load_json("parking_lots.json")
    raw_points = {(row["LAT"], row["LOT"]) for row in payload["GetParkInfo"]["row"]}

    _, items = parse_parking_lots(payload)

    assert raw_points == {(0.0, 0.0)}
    assert all(item.latitude is None and item.longitude is None for item in items)
    assert all(item.raw["LAT"] == 0.0 for item in items)


@pytest.mark.parametrize(
    ("lat", "lot", "expected"),
    [
        ("37.5665", "126.978", (37.5665, 126.978)),
        ("0", "126.978", (None, None)),
        ("37.5665", "0.0", (None, None)),
        ("126.978", "37.5665", (None, None)),  # 위경도가 뒤바뀐 값
        ("", "126.978", (None, None)),
    ],
)
def test_parking_lot_coordinates_must_fall_inside_korea(
    lat: str, lot: str, expected: tuple[float | None, float | None]
) -> None:
    payload = load_json("parking_lots.json")
    row = payload["GetParkInfo"]["row"][0]
    row["LAT"], row["LOT"] = lat, lot

    _, items = parse_parking_lots(payload)

    assert (items[0].latitude, items[0].longitude) == expected
