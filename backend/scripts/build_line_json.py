"""노선 JSON 만들기.

shared/lines/lineN.manual.json(손으로 적은 것) + 공공 API(역 목록, 평일 전체 시간표)로
shared/lines/lineN.json 을 만든다. 만든 파일은 git에 커밋한다.

    uv run python scripts/build_line_json.py            # 1호선
    uv run python scripts/build_line_json.py --line 4   # line4.manual.json 이 있을 때

일반 인증키만 쓴다(시간표 API는 호출 횟수 제한 없음). 실시간 역 ID(realtime_id)는
backend/data/ 에 있는 위치 응답(확인 스크립트·녹화)에서 관찰한 것만 채우고,
이전 lineN.json 에 있던 값은 지우지 않고 이어받는다.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from app.config import settings
from app.lines.build import LineBuildError, build_line, check_trips_follow_line, realtime_ids_from_positions
from app.sources.seoul_openapi import fetch_all_stations, fetch_line_timetables

KST = ZoneInfo("Asia/Seoul")
BACKEND = Path(__file__).resolve().parent.parent
LINES = BACKEND.parent / "shared" / "lines"
DATA = BACKEND / "data"


def observed_realtime_ids(realtime_name: str, aliases: dict[str, str]) -> dict[str, str]:
    rows: list[dict] = []
    for p in DATA.glob(f"api-check/*/positions.json"):
        body = json.loads(p.read_text())
        rows += [r for r in body.get("realtimePositionList") or [] if r.get("subwayNm") == realtime_name]
    for p in sorted(DATA.glob(f"recordings/{realtime_name}/*.jsonl.gz")):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            for line in f:
                try:
                    body = json.loads(line)["body"]
                except (ValueError, KeyError):
                    continue  # 녹화 중 끊긴 마지막 줄
                if isinstance(body, dict):
                    rows += body.get("realtimePositionList") or []
    return realtime_ids_from_positions(rows, aliases)


async def main() -> None:
    ap = argparse.ArgumentParser(description="노선 JSON 만들기")
    ap.add_argument("--line", default="1", help="호선 번호 (shared/lines/line<번호>.manual.json)")
    args = ap.parse_args()
    if not settings.seoul_openapi_key:
        raise SystemExit("backend/.env 에 SEOUL_OPENAPI_KEY 를 넣어 주세요.")

    manual_path = LINES / f"line{args.line}.manual.json"
    out_path = LINES / f"line{args.line}.json"
    manual = json.loads(manual_path.read_text())
    line_num = manual["line"]["line_num"]

    async with httpx.AsyncClient(timeout=30) as client:
        all_stations = await fetch_all_stations(client)
        line_stations = [s for s in all_stations if s["LINE_NUM"] == line_num]
        print(f"{manual['line']['name']}: 역 {len(line_stations)}개, 평일 시간표 받는 중 (호출 {len(line_stations) * 2}회)")
        timetable = await fetch_line_timetables(client, [s["STATION_CD"] for s in line_stations], week="1")
    print(f"시간표 {len(timetable)}행")

    previous = json.loads(out_path.read_text()) if out_path.exists() else {}
    realtime_ids = {s["name"]: s["realtime_id"] for s in previous.get("stations", []) if s.get("realtime_id")}
    realtime_ids |= observed_realtime_ids(manual["line"]["realtime_name"], manual.get("aliases", {}))

    try:
        line = build_line(
            manual=manual,
            line_stations=line_stations,
            all_stations=all_stations,
            timetable=timetable,
            timetable_day="weekday",
            realtime_ids=realtime_ids,
            generated_on=datetime.now(KST).date().isoformat(),
        )
    except LineBuildError as e:
        raise SystemExit(f"만들 수 없습니다: {e}") from e

    problems = check_trips_follow_line(line, timetable)
    out_path.write_text(json.dumps(line, ensure_ascii=False, indent=2) + "\n")

    name_of = {s["id"]: s["name"] for s in line["stations"]}
    print(f"\n저장: {out_path.relative_to(BACKEND.parent)}")
    for b in line["branches"]:
        st = [name_of[i] for i in b["stations"]]
        start = f"{name_of[b['from']]}에서 갈라짐, " if b["from"] else ""
        print(f"  {b['name']} ({b['style']}): {start}{st[0]} → {st[-1]}, {len(st)}개 역")
    for s in line["sections"]:
        st = [name_of[i] for i in s["stations"]]
        print(f"  구간 {s['name']}: {st[0]} … {st[-1]} ({len(st)}개)")
    runs = [seg for seg in line["segments"]]
    no_time = [f"{name_of[x['from']]}–{name_of[x['to']]}" for x in runs if None in x["run_seconds"].values()]
    print(f"  역 사이 {len(runs)}곳, 운행 시간 없는 곳: {no_time or '없음'}")
    secs = sorted(v for x in runs for v in x["run_seconds"].values() if v)
    print(f"  운행 시간 범위: {secs[0]}초 ~ {secs[-1]}초, 중간 {secs[len(secs) // 2]}초")
    have = sum(1 for s in line["stations"] if s["realtime_id"])
    print(f"  실시간 역 ID: {have}/{len(line['stations'])}개 관찰됨 (녹화가 쌓이면 다시 돌려 채움)")
    print(f"  환승역 {sum(1 for s in line['stations'] if s['transfers'])}개, 종착역 {sum(1 for s in line['stations'] if s['terminal'])}개")
    print(f"  열차 경로 검사: {'모든 열차가 노선을 따라감' if not problems else f'문제 {len(problems)}건'}")
    for p in problems[:10]:
        print(f"    ! {p}")


if __name__ == "__main__":
    asyncio.run(main())
