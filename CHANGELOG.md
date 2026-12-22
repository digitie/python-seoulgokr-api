# 변경 이력

## 다음 릴리스

- Python 기준을 3.12로 올렸다(`requires-python >=3.12`). 쓰는 앱이 모두 3.12다. CI도 3.12 하나로 돌린다. 공개 API와 해석 결과는 그대로다.
- **형식 변경(schema drift) 감지**: 서비스마다 "모델 필드 → 원천 키 alias" 표
  (`parsers/services.py`)를 두고 파서와 검사가 같은 표를 쓴다. 응답 row가 1개 이상인데
  어떤 필드의 alias가 **모든 row에서** 키로 없으면 `SeoulSchemaDriftError`
  (`SeoulParseError` 하위)를 낸다. 값이 빈 키와 일부 row에만 없는 희소 필드는 정상이다.
  메시지·속성에는 서비스, 사라진 필드와 alias, 처음 보는 키(사라진 이름과 닮은 키 먼저,
  최대 10개)만 싣고 값은 싣지 않는다. 기본은 실패이고 `SeoulOpenDataConfig(schema_drift="warn")`
  으로 경고(`SeoulSchemaDriftWarning`)만 내게 할 수 있다. 식별 키(id·이름·수신 시각)는
  항상, 값 키(속도·통행시간·주소 등)는 응답 row가 3개 이상일 때만 검사한다(row 1개에서는
  "모든 row에 없다"가 "이 row에 없다"와 같다). citydata 혼잡도는 `LIVE_PPLTN_STTS` 블록이
  있을 때만 검사한다. 형식 변경은 `seoulgokr` logger에도 매번 WARNING으로 남는다.
- `GetParkingInfo`(OA-21709) 실시간 응답은 좌표 키를 싣지 않는다(2026-12-02 실측). 이 두
  필드는 검사에서 명시적으로 빼고, `ParkingRealtime.latitude/longitude`는 항상 `None`이다.
  좌표는 `parking_lots()`(`GetParkInfo`)의 값을 `PKLT_CD`(`parking_lot_id`)로 붙인다.
- 주차장 위경도는 대한민국 범위(위도 33~39, 경도 124~132) 안의 쌍만 좌표로 본다. 원천이 좌표
  대신 싣는 `0.0`(2026-12-02 `GetParkInfo` 표본 5행 전부)이나 범위 밖 값은 둘 다 `None`이다.
- `INFO-000`과 양수 건수인데 row를 찾지 못한 응답은 빈 결과가 아니라 `SeoulParseError`다.
- `directAt`(급행) 7(특급)을 `True`로 읽고, 참·거짓 코드에 없는 값은 `False`가 아니라
  `None`으로 둔다(`lstcarAt` 포함).
- HTTP 기본 차단, `Retry-After` 공유 cooldown, envelope 검증, 전체역 opt-in과
  clean-install/secret-scan CI gate를 추가했다.
- 응답 provenance의 인증키 재귀 redaction, 주입 client timeout, credential별 limiter,
  hardened XML parsing과 malformed row 검증을 보강했다.
- 서울시 실시간 도로 소통, 지하철 도착·열차 위치·전체역 도착, 공영주차장,
  서울 실시간 도시데이터 provider facade 추가
- JSON/XML 공통 envelope, typed model, raw provenance, timeout/retry/backoff 추가
- `sample` 페이지 상한, 서비스별 최소 호출 간격, 선택적 일일 예산, key redaction 추가
- `kor-travel-map` 공통 인증키 환경변수 별칭 지원
- 서울 책방(서점) 현황정보 `OA-21062`(`TbSlibBookstoreInfo`): `bookstores()`·
  `iter_bookstore_pages()`, typed `SeoulBookstore`, 열 누락 drift 오류
  `SeoulBookstoreSchemaError`(`SeoulSchemaDriftError` 하위형, 한 행 누락도 거절·warn 모드에서도
  거절·`seoulgokr` logger WARNING), 총계 대조 오류 `SeoulBookstoreSnapshotError`
- `SeoulUpstreamError.failure_kind`: 일일 한도(`ERROR-337`·quota 문구)면 `"quota"`
