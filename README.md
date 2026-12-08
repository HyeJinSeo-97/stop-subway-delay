# stop-subway-delay
지하철 연착되지마

서울 지하철 1·4호선 열차의 실시간 위치와 지연을 보여 주는 웹 서비스입니다.

## 구조

```
stop-subway-delay/
├─ frontend/   React + TypeScript (Vite), Tailwind CSS v4, shadcn/ui → Vercel
├─ backend/    Python 3.12, FastAPI → 컨테이너
└─ shared/     화면과 서버가 같이 읽는 노선 JSON, 지연 단계 기준
```

폴더마다 의존성을 따로 설치합니다.

```bash
# frontend
cd frontend && npm install && cp .env.example .env.local
npm run dev                                      # http://localhost:5173

# backend (uv 필요)
cd backend && uv sync && cp .env.example .env     # .env에 인증키 채우기
uv run uvicorn app.main:app --reload             # http://localhost:8000/api/v1/health
```

Vercel 배포는 Root Directory를 `frontend`로 지정합니다.

환경 변수는 폴더마다 따로 둡니다: `backend/.env`(서버 인증키), `frontend/.env.local`(API 주소). 둘 다 커밋하지 않고 `.env.example`만 커밋합니다.
