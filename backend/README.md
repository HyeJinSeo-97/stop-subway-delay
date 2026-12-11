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

## 스크립트

```bash
uv run python scripts/check_api_data.py                        # 공공 API가 설계서 가정대로 주는지 확인
caffeinate -i uv run python scripts/record_positions.py --days 3   # 1호선 위치 응답 녹화 (평일 3일)
uv run python scripts/build_line_json.py                        # shared/lines/line1.json 만들기
uv run python scripts/analyze_recordings.py                    # 녹화를 시간표와 맞춰 분석 (실시간 키 안 씀)
```

- `record_positions.py`: 기본 06:30~09:30, 17:30~19:45에 20초 간격(하루 약 945회). `data/recordings/<호선>/<날짜>.jsonl.gz`에 원본 그대로 저장. 그 시간에 Mac이 켜져 있어야 하며, `caffeinate -i`는 잠자기를 막습니다(덮개를 닫으면 잠듦). `--days`는 오늘 남은 녹화 시간대가 있으면 오늘부터 셉니다.
- `analyze_recordings.py`: 신선도, 갱신 간격, 역 이동, 시간표 맞춤 비율과 지연, 상황 문장 단계(`shared/delay-tiers.json`의 `lineStatus`). `--status`는 상황 문장만, `--train 0422 2026-12-10`은 한 열차의 역별 지연.
- `check_api_data.py`와 `record_positions.py`는 실시간 키를 씁니다. 하루 1,000회 한도를 나눠 씁니다.

- `scripts/` 시간표·노선 데이터 받기와 변환
- `tools/replay/` 녹화한 API 응답 재생기
