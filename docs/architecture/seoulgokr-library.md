# 서울 Open Data provider 라이브러리 아키텍처

## 목표 경계

```text
소비 애플리케이션
        │ typed result + raw provenance
        ▼
seoulgokr client facade
        ├── source adapter (TrafficInfo / subway / parking / citydata)
        ├── parser (JSON/XML + source-specific fields)
        ├── async transport (httpx injection)
        ├── retry / error normalization
        ├── rate limiter / quota budget
        └── redaction / safe diagnostics
```

이 저장소는 provider 계층까지만 포함한다. 저장·분석·웹 API·scheduler는 소비
프로젝트의 책임이다.

현재 facade는 다음 source를 제공한다.

- `TrafficInfo` (`OA-13291`): link ID별 실시간 도로 속도·통행시간
- `realtimeStationArrival` (`OA-12764`): 역명별 실시간 도착
- `realtimePosition` (`OA-12601`): 공식 노선명별 열차 위치
- `realtimeStationArrival/ALL` (`OA-15799`): 전체역 도착 endpoint
- `GetParkingInfo`/`GetParkInfo` (`OA-21709`/`OA-13122`): 실시간·기준 주차정보
- `citydata` (`OA-21285`): 장소 단위 실시간 도시데이터와 nested block
- `TbSlibBookstoreInfo` (`OA-21062`): 서울 책방(서점) 현황정보. `bookstores()`는 한
  페이지, `iter_bookstore_pages()`는 전량을 받은 행 수로 전진하며 첫 페이지의
  `list_total_count`와 대조한다(총계 변경·조기 종료·초과·상한 초과는
  `SeoulBookstoreSnapshotError`). 문서화된 12열 중 하나라도 어느 행에서 빠지거나
  `list_total_count`가 없으면 `SeoulBookstoreSchemaError`(`SeoulSchemaDriftError` 하위형)다 —
  열 누락을 `None`으로 채우지 않고, `schema_drift="warn"`이어도 거절한다. 2026-12-02 운영
  전량(606행) 실측에서 12열은 모든 행에 있었고 `STORE_SEQ_NO`는 전부 정수, 좌표는 전부 수 문자열이었다. 추가 열은 `raw`에 보존한다. 좌표 열 이름이 뒤집혀 있다
  (`XCNTS`=위도, `YDNTS`=경도). 소비자: `kor-travel-map` 서울 책방 적재.

## 데이터 계약

- upstream service name과 field name을 raw provenance에 남긴다.
- typed model은 안정적으로 소비할 필드만 노출하되, `raw` mapping을 버리지 않는다.
- 필드 추가에 tolerant하고, 필수 필드 누락은 source별 parse error로 명확히 보고한다.
- 형식 변경 감지: 서비스별 "모델 필드 → 원천 키 alias" 표 하나를 파서와 검사가 함께
  쓴다. 응답 row 전체에서 어떤 필드의 alias가 키로 하나도 없으면(키 부재)
  `SeoulSchemaDriftError`다. 값이 빈 키, 일부 row에만 없는 희소 필드, 처음 보는 새 키는
  실패 사유가 아니다. 원천 명세상 통째로 없을 수 있는 필드는 표 옆에 이유와 함께 명시적으로
  뺀다(현재 `GetParkingInfo`의 좌표). 기본은 실패, `schema_drift="warn"`은 경고만 낸다.
  식별 키는 항상, 값 키는 응답 row 3개 이상일 때만 본다. citydata는 장소 객체 하나라
  `AREA_NM`·`AREA_CD`와(블록이 있을 때) 혼잡도만 본다. 형식 변경은 `seoulgokr` logger에도
  매번 남긴다.
- 주차장 좌표: 실시간 `GetParkingInfo`(OA-21709)는 좌표를 싣지 않는다. 좌표가 필요하면 기준정보
  `GetParkInfo`(OA-13122)의 `LAT`/`LOT`를 `PKLT_CD`로 붙인다. 위경도는 대한민국 범위 안의
  쌍만 좌표로 보고, `0.0`·범위 밖 값은 `None`이다(원문은 `raw`).
- `observed_at`/`recptnDt`/`CUR_PRK_TIME`과 provider가 요청한 `fetched_at`을 구분한다.
- `list_total_count`는 pagination 계획에 사용하되, 실시간 API에서 과도한 전체 조회를
  유도하지 않도록 caller의 상한을 둔다. 전체역 endpoint는 pagination 없는 upstream
  계약을 따르므로 기본 30초 간격과 daily budget을 적용한다.

## 보안·운영 경계

- API key는 `SecretStr`와 canonical `SEOUL_OPEN_DATA_API_KEY`로 보관하고,
  `kor-travel-map` 공통 별칭을 환경변수에서만 fallback으로 읽는다.
- key가 URL path에 들어가는 upstream 계약은 redacted request descriptor로만 기록한다.
- 공식 문서가 HTTP URL을 제시하므로 실제 운영 전 HTTPS/TLS 보장을 검증한다.
- 모든 외부 호출은 timeout, bounded retry, per-service limiter를 거친다.
- 응답 body는 `max_response_bytes`로 제한하고, 전체역 caller 상한과 paginated page 크기
  상한은 typed model 변환 전에 적용한다.
- cooldown과 shared concurrency policy는 동시 호출에서 확장·교체 race가 발생하지 않도록
  limiter state에 고정한다.
- shared limiter는 동일 credential·endpoint·이벤트 루프에서 quota를 공유하며,
  `quota_timezone`이 다르면 scope를 조용히 분리하지 않고 설정 충돌로 거부한다.
- provider는 인증키가 없으면 명확한 configuration error를 내고, 임의의 sample/live
  전환을 하지 않는다.
- `max_retries`는 transport와 application parser가 공유하는 논리 호출 단위의 bounded
  budget이며, 재시도 계층마다 별도로 초기화하지 않는다.
- 설정 오류 traceback과 raw/provenance payload에는 API key가 남지 않도록 raw·percent-encoded
  표현을 함께 정리한다.
