# backend

FastAPI 서버: 공공 API 수집, 지연 계산, 화면용 API·SSE.

```bash
uv sync                                   # 의존성 설치 (.venv)
cp .env.example .env                      # 인증키 채우기
uv run uvicorn app.main:app --reload      # http://localhost:8000/api/v1/health
uv run pytest
```

## 구조: 기능별 모듈

```
src/app/
├─ main.py      앱 시작, 라우터 연결
├─ config.py    설정(.env)
├─ core/        공통: HTTP 클라이언트, DB 연결, 운행일 시각
├─ sources/     공공 API 호출만 (녹화 재생 때 이 모듈만 바꿔 끼움)
├─ lines/       노선·역 데이터, 역 이름 별칭표
├─ timetable/   시간표, 첫차·막차, 열차번호 매칭
├─ delay/       지연 계산, 지연 단계
├─ collector/   접속할 때만 도는 수집기, 하루 한도
├─ live/        /live API, SSE
├─ stations/    역 드로어 도착 정보 API
└─ issues/      AI 이슈 (7주차)
```

- 모듈 안에는 필요한 것만: `router.py`(API), `service.py`(로직), `schemas.py`(응답 모양), `repository.py`(DB)
- import는 아래 층으로만: `config·core` → `sources` → `lines` → `timetable` → `delay` → `collector` → `live` → `stations·issues`. `tests/test_layers.py`가 어기면 실패합니다.
- 시간표·지연 계산은 I/O 없는 함수로 둬서 녹화한 응답으로 바로 테스트합니다.

- `scripts/` 시간표·노선 데이터 받기와 변환
- `tools/replay/` 녹화한 API 응답 재생기
