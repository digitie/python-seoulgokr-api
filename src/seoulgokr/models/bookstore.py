"""서울 책방(서점) 현황정보 typed model (`OA-21062`, ``TbSlibBookstoreInfo``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SeoulBookstore(BaseModel):
    """책방 한 행.

    모든 typed field에 **기본값이 없다** — parser가 원천 열을 하나하나 명시적으로
    넘겨야 만들어진다. 원천 열이 사라졌을 때 모델 기본값이 조용히 ``None``을 채우는
    일을 구조적으로 막기 위해서다(열 누락은 parser가
    :class:`~seoulgokr.errors.SeoulBookstoreSchemaError`로 거절한다).
    값이 비어 있는 열(``""``)은 ``None``이 된다 — 그것은 열 누락이 아니라 원천 값이다.

    좌표 열 이름이 **뒤집혀 있다**: 원천의 ``XCNTS``가 위도, ``YDNTS``가 경도다
    (2026-09-19 live 응답 ``XCNTS=37.557…``, ``YDNTS=126.922…``).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    store_seq_no: int = Field(description="책방 일련번호 (STORE_SEQ_NO)")
    store_name: str | None = Field(description="책방 이름 (STORE_NAME)")
    gu_code: str | None = Field(description="자치구 코드 (GU_CODE)")
    district_name: str | None = Field(description="자치구 이름 (CODE_VALUE)")
    address: str | None = Field(description="주소, 시 이름 없이 온다 (ADRES)")
    phone: str | None = Field(description="전화번호 (TEL_NO)")
    homepage_url: str | None = Field(description="홈페이지 (HMPG_URL)")
    store_type: str | None = Field(description="책방 구분 코드 (STORE_TYPE)")
    store_type_name: str | None = Field(description="책방 구분 이름 (STORE_TYPE_NAME)")
    latitude: float | None = Field(description="위도 (XCNTS — 이름과 달리 위도)")
    longitude: float | None = Field(description="경도 (YDNTS — 이름과 달리 경도)")
    sns_url: str | None = Field(description="SNS 주소 (SNS)")
    raw: Mapping[str, Any] = Field(exclude=True)
