"""서울 공영주차장 typed models."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ParkingRealtime(BaseModel):
    """공영주차장 실시간 주차대수(OA-21709 ``GetParkingInfo``).

    원천 응답에 좌표가 없다(2026-12-02 실측) — ``latitude``/``longitude``는 항상 ``None``이다.
    좌표는 기준정보 :class:`ParkingLot`(``GetParkInfo``)의 값을 ``parking_lot_id``
    (``PKLT_CD``)로 붙인다.
    """

    model_config = ConfigDict(extra="allow")

    parking_lot_id: str | None = None
    parking_lot_name: str | None = None
    address: str | None = None
    capacity: int | None = None
    current_vehicle_count: int | None = Field(
        default=None, description="현재 주차 차량 수"
    )
    current_update_time: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    raw: Mapping[str, Any] = Field(default_factory=dict, exclude=True)


class ParkingLot(BaseModel):
    """공영주차장 기준정보(OA-13122 ``GetParkInfo``).

    ``latitude``/``longitude``는 대한민국 범위(위도 33~39, 경도 124~132) 안의 쌍만 싣는다.
    원천이 좌표 대신 싣는 ``0.0``이나 범위 밖 값은 둘 다 ``None``이다(원문은 ``raw``).
    """

    model_config = ConfigDict(extra="allow")

    parking_lot_id: str | None = None
    parking_lot_name: str | None = None
    address: str | None = None
    capacity: int | None = None
    operation_type: str | None = None
    weekday_open_time: str | None = None
    weekday_close_time: str | None = None
    saturday_open_time: str | None = None
    saturday_close_time: str | None = None
    holiday_open_time: str | None = None
    holiday_close_time: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    last_data_sync_time: str | None = None
    raw: Mapping[str, Any] = Field(default_factory=dict, exclude=True)
