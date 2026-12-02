Closes #

## 개요
<!-- 무엇을 왜 바꿨는지 한두 줄 -->

## 변경 내용
- 

## 확인 방법
<!-- Swagger 요청 예시, 테스트 이름 등. X-User-Id: 1(작업자) / 2(관리자) / 3(작업자) -->
- `make test`

## 실행 결과
<!-- 만든 결과물: API 응답 JSON, 화면 캡처 등. 없으면 지운다 -->

## 쿼리 실행 계획
<!-- 쿼리를 추가·변경했으면 EXPLAIN (ANALYZE, BUFFERS) 결과와 한 줄 해석 (AGENTS.md 「쿼리 실행 계획」 참고). 없으면 "해당 없음" -->

## 체크리스트
- [ ] 자기 담당 폴더만 수정했다 (다른 영역은 담당자에게 요청)
- [ ] `make lint`, `make test` 통과
- [ ] 새 API에 테스트를 추가했다
- [ ] 쿼리를 추가·변경했으면 EXPLAIN ANALYZE 결과를 붙였다
- [ ] 상태 변경은 `change_status()`, 타임라인은 `add_event()`로만 했다
- [ ] 의존성·환경변수를 바꿨으면 `uv.lock`·`.env.example`도 반영했다
