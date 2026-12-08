# backend

FastAPI 서버: 공공 API 수집, 지연 계산, 화면용 API·SSE.

```bash
uv sync                                   # 의존성 설치 (.venv)
cp .env.example .env                      # 인증키 채우기
uv run uvicorn app.main:app --reload      # http://localhost:8000/api/v1/health
uv run pytest
```

- `src/app/` 서버 코드
- `scripts/` 시간표·노선 데이터 받기와 변환
- `tools/replay/` 녹화한 API 응답 재생기
