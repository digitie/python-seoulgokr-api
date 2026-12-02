"""서비스별 row를 typed model로 변환한다."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..errors import SeoulParseError
from ..models.citydata import CityData
from ..models.parking import ParkingLot, ParkingRealtime
from ..models.subway import SubwayArrival, SubwayPosition
from ..models.traffic import TrafficInfo
from .common import (
    ParsedEnvelope,
    datetime_value,
    extract_citydata_envelope,
    extract_envelope,
    first_value,
    float_value,
    int_value,
    text_value,
)
from .schema_drift import FieldAliases, SchemaDriftMode, check_schema_drift

# 모델 필드 → 원천 키 alias 표. 파서는 이 표로 값을 읽고, 같은 표로 형식 변경을 검사한다
# (:func:`check_schema_drift`). 키 비교는 대소문자·밑줄을 무시한다.
TRAFFIC_INFO_FIELDS: FieldAliases = {
    "link_id": ("link_id",),
    "process_speed_kph": ("prcs_spd",),
    "process_travel_time_seconds": ("prcs_trv_time",),
}
SUBWAY_ARRIVAL_FIELDS: FieldAliases = {
    "subway_id": ("subwayId",),
    "subway_name": ("subwayNm",),
    "updn_line": ("updnLine",),
    "train_line_name": ("trainLineNm",),
    "station_id": ("statnId",),
    "station_name": ("statnNm",),
    "station_fid": ("statnFid",),
    "station_tid": ("statnTid",),
    "destination_name": ("bstatnNm", "statnTnm"),
    "train_no": ("btrainNo", "trainNo"),
    "arrival_seconds": ("barvlDt",),
    "received_at": ("recptnDt",),
    "arrival_message": ("arvlMsg1", "arvlMsg2"),
    "arrival_message_2": ("arvlMsg2",),
    "arrival_message_3": ("arvlMsg3",),
    "arrival_code": ("arvlCd",),
    "last_car": ("lstcarAt",),
}
SUBWAY_POSITION_FIELDS: FieldAliases = {
    "subway_id": ("subwayId",),
    "subway_name": ("subwayNm",),
    "station_id": ("statnId",),
    "station_name": ("statnNm",),
    "train_no": ("trainNo",),
    "last_received_date": ("lastRecptnDt",),
    "received_at": ("recptnDt",),
    "updn_line": ("updnLine",),
    "destination_station_id": ("statnTid",),
    "destination_name": ("statnTnm",),
    "train_status": ("trainSttus",),
    "express": ("directAt",),
    "last_car": ("lstcarAt",),
}
PARKING_REALTIME_FIELDS: FieldAliases = {
    "parking_lot_id": ("PKLT_CD",),
    "parking_lot_name": ("PKLT_NM",),
    "address": ("ADDR",),
    "capacity": ("TPKCT",),
    "current_vehicle_count": ("NOW_PRK_VHCL_CNT",),
    "current_update_time": ("NOW_PRK_VHCL_UPDT_TM",),
    "latitude": ("LAT", "Y座標"),
    "longitude": ("LNG", "X座標"),
}
# OA-21709 실시간 응답은 좌표를 싣지 않는다(2026-12-02 실측 row 42개 키 — LAT/LNG 없음).
# 좌표는 기준정보(GetParkInfo)의 LAT/LOT를 PKLT_CD로 붙여야 한다. 모델 필드는 남기되 검사에서
# 뺀다 — 원천이 좌표를 다시 싣기 전까지 두 필드는 항상 None이다.
PARKING_REALTIME_OPTIONAL = frozenset({"latitude", "longitude"})
PARKING_LOT_FIELDS: FieldAliases = {
    "parking_lot_id": ("PKLT_CD",),
    "parking_lot_name": ("PKLT_NM",),
    "address": ("ADDR",),
    "capacity": ("TPKCT",),
    "operation_type": ("OPRT_STTS", "OPRT_TYPE", "OPER_SE_NM"),
    "weekday_open_time": ("WD_OPR_STRT_TM", "WD_OPER_BGNG_TM"),
    "weekday_close_time": ("WD_OPR_END_TM", "WD_OPER_END_TM"),
    "saturday_open_time": ("SAT_OPR_STRT_TM", "WE_OPER_BGNG_TM"),
    "saturday_close_time": ("SAT_OPR_END_TM", "WE_OPER_END_TM"),
    "holiday_open_time": (
        "LH_OPR_STRT_TM",
        "LHLDY_OPER_BGNG_TM",
        "LHLDY_BGNG",
        "holiday_open_time",
    ),
    "holiday_close_time": (
        "LH_OPR_END_TM",
        "LHLDY_OPER_END_TM",
        "LHLDY",
        "holiday_close_time",
    ),
    "latitude": ("LAT",),
    "longitude": ("LNG", "LOT"),
    "last_data_sync_time": ("LAST_DATA_SYNC_TM",),
}
# citydata는 row 목록이 아니라 장소 객체 하나다. 혼잡도는 최상위 또는 LIVE_PPLTN_STTS 첫
# 항목에 있어 두 mapping의 키를 합쳐 검사한다.
# 서비스별 식별 키 — row 수와 무관하게 항상 검사한다. 나머지는 값 키(row 3개 이상일 때만).
TRAFFIC_INFO_IDENTITY = frozenset({"link_id"})
"""``prcs_spd``·``prcs_trv_time``은 값 키다."""
SUBWAY_ARRIVAL_IDENTITY = frozenset(
    {"subway_id", "station_id", "station_name", "train_no", "received_at"}
)
SUBWAY_POSITION_IDENTITY = frozenset(
    {"subway_id", "station_id", "station_name", "train_no", "received_at"}
)
PARKING_REALTIME_IDENTITY = frozenset({"parking_lot_id", "parking_lot_name"})
PARKING_LOT_IDENTITY = frozenset({"parking_lot_id", "parking_lot_name"})
CITYDATA_IDENTITY = frozenset({"area_name", "area_code"})
CITYDATA_CONGESTION = frozenset({"area_congestion_level", "area_congestion_message"})
"""``LIVE_PPLTN_STTS`` 블록이 있을 때만 식별 키로 검사한다. 블록이 없거나 비면 선택 필드다
(파서도 ``{}``로 대신한다). 교통·주차·지하철 블록은 값 키라 장소 객체 하나에서는 보지 않는다."""

CITYDATA_FIELDS: FieldAliases = {
    "area_name": ("AREA_NM",),
    "area_code": ("AREA_CD",),
    "area_congestion_level": ("AREA_CONGEST_LV", "AREA_CONGEST_LVL"),
    "area_congestion_message": ("AREA_CONGEST_MSG",),
    "road_traffic": ("ROAD_TRAFFIC_STTS", "ROAD_TRAFFIC"),
    "parking": ("PRK_STTS", "PARKING"),
    "subway": ("SUB_STTS", "SUBWAY"),
}

# 대한민국 좌표 범위(WGS84). 원천은 좌표가 없을 때 0.0을 싣는다(2026-12-02 GetParkInfo 표본
# 5행 모두 LAT=LOT=0.0) — 범위 밖 값은 좌표가 아니라 결측이다.
_KOREA_LAT = (33.0, 39.0)
_KOREA_LON = (124.0, 132.0)

_EXPRESS_TRUE = frozenset({"1", "7"})
"""``directAt`` — 1 급행, 7 특급, 0 아님(서울 지하철 실시간 열차 위치 명세)."""
_FLAG_TRUE = frozenset({"1", "true", "y", "yes", "예"})
_FLAG_FALSE = frozenset({"0", "false", "n", "no", "아니오"})


def _korea_point(
    lat: float | None, lon: float | None
) -> tuple[float | None, float | None]:
    """대한민국 범위 안의 위경도 쌍만 좌표로 본다. 하나라도 밖(0.0 포함)이면 둘 다 ``None``."""

    if lat is None or lon is None:
        return None, None
    if not (_KOREA_LAT[0] <= lat <= _KOREA_LAT[1] and _KOREA_LON[0] <= lon <= _KOREA_LON[1]):
        return None, None
    return lat, lon


def _flag(
    row: Mapping[str, Any], *names: str, true: frozenset[str] = _FLAG_TRUE
) -> bool | None:
    """알려진 참·거짓 코드만 bool로 바꾼다. 모르는 코드는 ``False``가 아니라 ``None``이다."""

    value = text_value(row, *names)
    if value is None:
        return None
    normalized = value.lower()
    if normalized in true:
        return True
    if normalized in _FLAG_FALSE:
        return False
    return None


def parse_traffic_info(
    payload: Mapping[str, Any],
    *,
    max_items: int | None = None,
    schema_drift: SchemaDriftMode = "raise",
) -> tuple[ParsedEnvelope, tuple[TrafficInfo, ...]]:
    envelope = extract_envelope(payload, service="TrafficInfo", max_rows=max_items)
    fields = TRAFFIC_INFO_FIELDS
    items: list[TrafficInfo] = []
    for row in envelope.rows:
        link_id = text_value(row, *fields["link_id"])
        if not link_id:
            raise SeoulParseError("TrafficInfo row에 link_id가 없습니다")
        items.append(
            TrafficInfo(
                link_id=link_id,
                process_speed_kph=float_value(row, *fields["process_speed_kph"]),
                process_travel_time_seconds=int_value(
                    row, *fields["process_travel_time_seconds"]
                ),
                raw=dict(row),
            )
        )
    check_schema_drift(
        envelope.rows,
        service="TrafficInfo",
        fields=fields,
        identity=TRAFFIC_INFO_IDENTITY,
        mode=schema_drift,
    )
    return envelope, tuple(items)


def parse_subway_arrivals(
    payload: Mapping[str, Any],
    *,
    max_items: int | None = None,
    schema_drift: SchemaDriftMode = "raise",
) -> tuple[ParsedEnvelope, tuple[SubwayArrival, ...]]:
    envelope = extract_envelope(
        payload, service="realtimeStationArrival", max_rows=max_items
    )
    items = tuple(_arrival(row) for row in envelope.rows)
    check_schema_drift(
        envelope.rows,
        service="realtimeStationArrival",
        fields=SUBWAY_ARRIVAL_FIELDS,
        identity=SUBWAY_ARRIVAL_IDENTITY,
        mode=schema_drift,
    )
    return envelope, items


def parse_subway_positions(
    payload: Mapping[str, Any],
    *,
    max_items: int | None = None,
    schema_drift: SchemaDriftMode = "raise",
) -> tuple[ParsedEnvelope, tuple[SubwayPosition, ...]]:
    envelope = extract_envelope(payload, service="realtimePosition", max_rows=max_items)
    items = tuple(_position(row) for row in envelope.rows)
    check_schema_drift(
        envelope.rows,
        service="realtimePosition",
        fields=SUBWAY_POSITION_FIELDS,
        identity=SUBWAY_POSITION_IDENTITY,
        mode=schema_drift,
    )
    return envelope, items


def _position(row: Mapping[str, Any]) -> SubwayPosition:
    _require_identifier(row, "realtimePosition", "trainNo", "statnId", "statnNm")
    f = SUBWAY_POSITION_FIELDS
    return SubwayPosition(
        subway_id=text_value(row, *f["subway_id"]),
        subway_name=text_value(row, *f["subway_name"]),
        station_id=text_value(row, *f["station_id"]),
        station_name=text_value(row, *f["station_name"]),
        train_no=text_value(row, *f["train_no"]),
        last_received_date=text_value(row, *f["last_received_date"]),
        received_at=datetime_value(row, *f["received_at"]),
        updn_line=text_value(row, *f["updn_line"]),
        destination_station_id=text_value(row, *f["destination_station_id"]),
        destination_name=text_value(row, *f["destination_name"]),
        train_status=text_value(row, *f["train_status"]),
        express=_flag(row, *f["express"], true=_EXPRESS_TRUE),
        last_car=_flag(row, *f["last_car"]),
        raw=dict(row),
    )


def parse_parking_realtime(
    payload: Mapping[str, Any],
    *,
    max_items: int | None = None,
    schema_drift: SchemaDriftMode = "raise",
) -> tuple[ParsedEnvelope, tuple[ParkingRealtime, ...]]:
    envelope = extract_envelope(payload, service="GetParkingInfo", max_rows=max_items)
    items = tuple(_parking_realtime(row) for row in envelope.rows)
    check_schema_drift(
        envelope.rows,
        service="GetParkingInfo",
        fields=PARKING_REALTIME_FIELDS,
        identity=PARKING_REALTIME_IDENTITY,
        optional=PARKING_REALTIME_OPTIONAL,
        mode=schema_drift,
    )
    return envelope, items


def _parking_realtime(row: Mapping[str, Any]) -> ParkingRealtime:
    _require_identifier(row, "GetParkingInfo", "PKLT_CD", "PKLT_NM")
    f = PARKING_REALTIME_FIELDS
    latitude, longitude = _korea_point(
        float_value(row, *f["latitude"]), float_value(row, *f["longitude"])
    )
    return ParkingRealtime(
        parking_lot_id=text_value(row, *f["parking_lot_id"]),
        parking_lot_name=text_value(row, *f["parking_lot_name"]),
        address=text_value(row, *f["address"]),
        capacity=int_value(row, *f["capacity"]),
        current_vehicle_count=int_value(row, *f["current_vehicle_count"]),
        current_update_time=text_value(row, *f["current_update_time"]),
        latitude=latitude,
        longitude=longitude,
        raw=dict(row),
    )


def parse_parking_lots(
    payload: Mapping[str, Any],
    *,
    max_items: int | None = None,
    schema_drift: SchemaDriftMode = "raise",
) -> tuple[ParsedEnvelope, tuple[ParkingLot, ...]]:
    envelope = extract_envelope(payload, service="GetParkInfo", max_rows=max_items)
    items = tuple(_parking_lot(row) for row in envelope.rows)
    check_schema_drift(
        envelope.rows,
        service="GetParkInfo",
        fields=PARKING_LOT_FIELDS,
        identity=PARKING_LOT_IDENTITY,
        mode=schema_drift,
    )
    return envelope, items


def _parking_lot(row: Mapping[str, Any]) -> ParkingLot:
    _require_identifier(row, "GetParkInfo", "PKLT_CD", "PKLT_NM")
    f = PARKING_LOT_FIELDS
    latitude, longitude = _korea_point(
        float_value(row, *f["latitude"]), float_value(row, *f["longitude"])
    )
    return ParkingLot(
        parking_lot_id=text_value(row, *f["parking_lot_id"]),
        parking_lot_name=text_value(row, *f["parking_lot_name"]),
        address=text_value(row, *f["address"]),
        capacity=int_value(row, *f["capacity"]),
        operation_type=text_value(row, *f["operation_type"]),
        weekday_open_time=text_value(row, *f["weekday_open_time"]),
        weekday_close_time=text_value(row, *f["weekday_close_time"]),
        saturday_open_time=text_value(row, *f["saturday_open_time"]),
        saturday_close_time=text_value(row, *f["saturday_close_time"]),
        holiday_open_time=text_value(row, *f["holiday_open_time"]),
        holiday_close_time=text_value(row, *f["holiday_close_time"]),
        latitude=latitude,
        longitude=longitude,
        last_data_sync_time=text_value(row, *f["last_data_sync_time"]),
        raw=dict(row),
    )


def parse_citydata(
    payload: Mapping[str, Any],
    *,
    max_items: int | None = None,
    schema_drift: SchemaDriftMode = "raise",
) -> tuple[ParsedEnvelope, tuple[CityData, ...]]:
    envelope = extract_citydata_envelope(payload, service="citydata")
    if envelope.result_code == "INFO-200":
        return envelope, ()
    data = envelope.service_payload
    live_population = first_value(data, "LIVE_PPLTN_STTS")
    live_population_row = (
        live_population[0]
        if isinstance(live_population, list)
        and live_population
        and isinstance(live_population[0], Mapping)
        else live_population
    )
    if not isinstance(live_population_row, Mapping):
        live_population_row = {}
    if not data or not text_value(data, "AREA_NM", "area_nm"):
        raise SeoulParseError("citydata INFO-000 응답에 CITYDATA 영역 정보가 없습니다")
    has_live_population = bool(live_population_row)
    check_schema_drift(
        ({**live_population_row, **data},),
        service="citydata",
        fields=CITYDATA_FIELDS,
        identity=CITYDATA_IDENTITY | (CITYDATA_CONGESTION if has_live_population else set()),
        optional=() if has_live_population else CITYDATA_CONGESTION,
        mode=schema_drift,
    )
    return envelope, (
        CityData(
            area_name=text_value(data, *CITYDATA_FIELDS["area_name"]),
            area_code=text_value(data, *CITYDATA_FIELDS["area_code"]),
            area_congestion_level=text_value(
                data, "AREA_CONGEST_LV", "AREA_CONGEST_LVL"
            )
            or text_value(live_population_row, "AREA_CONGEST_LV", "AREA_CONGEST_LVL"),
            area_congestion_message=text_value(data, "AREA_CONGEST_MSG")
            or text_value(live_population_row, "AREA_CONGEST_MSG"),
            road_traffic=_raw_block(data, "ROAD_TRAFFIC_STTS", "ROAD_TRAFFIC"),
            parking=_raw_block(data, "PRK_STTS", "PARKING"),
            subway=_raw_block(data, "SUB_STTS", "SUBWAY"),
            raw=dict(data),
        ),
    ) if data else ()


def _arrival(row: Mapping[str, Any]) -> SubwayArrival:
    _require_identifier(row, "realtimeStationArrival", "statnId", "statnNm")
    f = SUBWAY_ARRIVAL_FIELDS
    return SubwayArrival(
        subway_id=text_value(row, *f["subway_id"]),
        subway_name=text_value(row, *f["subway_name"]),
        updn_line=text_value(row, *f["updn_line"]),
        train_line_name=text_value(row, *f["train_line_name"]),
        station_id=text_value(row, *f["station_id"]),
        station_name=text_value(row, *f["station_name"]),
        station_fid=text_value(row, *f["station_fid"]),
        station_tid=text_value(row, *f["station_tid"]),
        destination_name=text_value(row, *f["destination_name"]),
        train_no=text_value(row, *f["train_no"]),
        arrival_seconds=int_value(row, *f["arrival_seconds"]),
        received_at=datetime_value(row, *f["received_at"]),
        arrival_message=text_value(row, *f["arrival_message"]),
        arrival_message_2=text_value(row, *f["arrival_message_2"]),
        arrival_message_3=text_value(row, *f["arrival_message_3"]),
        arrival_code=text_value(row, *f["arrival_code"]),
        last_car=_flag(row, *f["last_car"]),
        raw=dict(row),
    )


def _raw_block(mapping: Mapping[str, Any], *names: str) -> Any:
    value = first_value(mapping, *names)
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, list):
        return [dict(item) if isinstance(item, Mapping) else item for item in value]
    return {}


def _require_identifier(row: Mapping[str, Any], service: str, *names: str) -> None:
    if not any(text_value(row, name) for name in names):
        raise SeoulParseError(f"{service} row에 식별 필드가 없습니다")
