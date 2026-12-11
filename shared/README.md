# shared

화면(`frontend`)과 서버(`backend`)가 같이 읽는 파일입니다. 손으로 고치지 말고 원본을 바꾼 뒤 다시 생성합니다.

- `delay-tiers.json`: 지연 단계 기준(분). 단계별 색은 frontend 테마에 둡니다.
- `stations.json`: 역 검색용 전체 역 목록(모든 노선). **생성 파일이라 손으로 고치지 않습니다.**
  `cd backend && uv run python scripts/build_stations.py` 로 다시 만듭니다. 역 하나가 한 줄이고, `lines` 는 노선 순서(1~9호선 먼저)대로입니다.
  - `lines`: 노선마다 역 목록 API의 이름(`code`), id, 화면 이름, 표시(`badge`: 숫자 노선은 숫자, 나머지는 짧은 글자), 색
  - `stations`: 역 id, 보여 줄 이름, 찾는 이름들(`search`), 서는 노선과 그 노선의 역 코드(시간표 API의 `STATION_CD`)
- `stations.manual.json`: 역 목록 API로 알 수 없어 손으로 적는 것. 고칠 때는 이 파일을 고친 뒤 다시 생성합니다.
  - `lines`: 노선 이름·표시·색. 역 목록에 여기 없는 노선이 나오면 생성이 멈춥니다
  - `names`: 보여 줄 이름 바꾸기 (`시청.용인대` → `시청·용인대`)
  - `merge`: 노선마다 이름이 달라도 같은 역 (`총신대입구`·`이수` → `총신대입구(이수)`)
  - `split`: 이름만 같고 떨어진 다른 역 (2호선 신촌과 경의중앙선 신촌)
- `lines/lineN.json`: 호선별 노선 JSON. **생성 파일이라 손으로 고치지 않습니다.**
  `cd backend && uv run python scripts/build_line_json.py --line N` 으로 다시 만듭니다.
- `lines/lineN.manual.json`: 공공 API로 알 수 없어 손으로 적는 것. 고칠 때는 이 파일을 고친 뒤 다시 생성합니다.
  - `main`: 본선의 위·아래 끝 역 (위쪽 끝으로 가는 쪽이 상행)
  - `branches`: 지선 끝 역마다 이름과 그리는 모양 (`column` 옆 줄, `stub` 짧은 가지)
  - `operators`: 운영 기관 (기본값과 서울교통공사 역 목록)
  - `sections`: 구간 요약 묶음 (역 범위)
  - `aliases`: 위치 API 역 이름 → 역 목록 이름

## lineN.json 구조

| 필드 | 내용 |
|---|---|
| `stations` | 역 ID(시간표 API의 `STATION_CD`), 이름, 운영 기관, 환승 호선, 종착역·분기역 여부, 실시간 역 ID(`statnId`, 관찰된 것만) |
| `branches` | 본선과 지선. 각 역 ID를 위쪽(상행 쪽)부터 순서대로. 지선은 갈라지는 역(`from`) |
| `segments` | 이웃한 두 역(`from`이 위쪽)과 역 사이 운행 시간(초, `down` 하행·`up` 상행). 평일 일반 열차 시간표의 중간값 |
| `sections` | 구간 요약 묶음별 역 ID |
| `aliases` | 위치 API 역 이름 → 역 목록 이름 |

역 순서와 분기는 시간표에서 일반 열차가 연달아 서는 역을 이어 계산합니다. 생성할 때 역 목록의 모든 역이 한 번씩 들어갔는지, 모든 열차(급행 포함)가 노선을 따라가는지 검사합니다.
