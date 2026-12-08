# frontend

React + TypeScript (Vite), Tailwind CSS v4, shadcn/ui.

```bash
npm install
cp .env.example .env.local
npm run dev      # http://localhost:5173
npm run build
npm run lint
```

## 구조: Feature-Sliced Design (FSD)

```
src/
├─ app/        앱 시작, 전역 스타일(app/styles/index.css)
├─ pages/      화면 단위 (main, …)
├─ widgets/    화면의 큰 덩어리 (노선도, 역 드로어, …)
├─ features/   사용자 동작 (호선 전환, 내 구간, 즐겨찾기, …)
├─ entities/   데이터 단위 (열차, 역, 노선)
└─ shared/     어디서나 쓰는 것
   ├─ ui/      shadcn 컴포넌트 (`npx shadcn@latest add <name>`로 추가, 복사된 코드를 직접 고쳐 씀)
   ├─ lib/     유틸 (cn 등)
   ├─ api/     서버 호출, 응답 타입(서버 OpenAPI에서 생성, 손으로 고치지 않음)
   └─ config/  환경 변수 등
```

- 위 층은 아래 층만 import합니다 (app → pages → widgets → features → entities → shared). 같은 층의 다른 슬라이스끼리는 import하지 않습니다.
- 슬라이스 밖에서는 슬라이스의 `index.ts`로만 가져옵니다 (예: `import { MainPage } from '@/pages/main'`).
- `@/` 는 `src/` 를 가리킵니다.
- 저장소 최상위 `shared/`(노선 JSON, 지연 기준)와 `src/shared/`는 다른 폴더입니다.
