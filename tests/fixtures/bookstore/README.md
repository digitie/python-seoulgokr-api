# 서울 책방(OA-21062, `TbSlibBookstoreInfo`) fixture

손으로 다듬지 않은 실측 응답 조각이다. 출처는 소비 프로젝트 `kor-travel-map`의
테스트가 2026-09-19 live 응답에서 그대로 옮겨 둔 값이다.

- `live_row_2026-09-19.json` — live 응답의 `row` 한 행. `STORE_SEQ_NO`가 JSON number
  (`2283.0`)이고 `STORE_TYPE_NAME`에 꼬리 공백이 있으며 `HMPG_URL`이 빈 문자열인 것까지
  원천이 실제로 주는 모양이다. `XCNTS`가 위도, `YDNTS`가 경도다(이름과 반대).
- `past_the_end_info_200.json` — 총계를 넘는 범위를 요청했을 때의 live 응답. 서비스
  봉투 없이 `RESULT`만 온다.

봉투(`list_total_count`·`RESULT`)는 테스트가 이 행을 감싸 만든다. 인증 실패는 `json`을
요청해도 XML `<RESULT><CODE>INFO-100</CODE>…`로 온다(같은 날 실측) — 테스트가 그 모양을
인라인으로 쓴다.
