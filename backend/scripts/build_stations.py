"""역 검색용 전체 역 목록 만들기.

역 목록 API(모든 호선) + shared/stations.manual.json(손으로 적은 것)으로
shared/stations.json 을 만든다. 만든 파일은 git에 커밋하고, 화면은 이 파일만 읽어
휴대폰 안에서 역을 찾는다(검색할 때마다 API를 부르지 않음).

    uv run python scripts/build_stations.py

일반 인증키만 쓴다. 새 역·새 노선이 생기면 다시 돌린다. 역 목록에 manual 파일에
없는 노선이 나오면 멈추므로, 그 노선의 이름·표시·색을 manual 파일에 적고 다시 돌린다.

API는 '역 × 호선'마다 한 줄이라(금정 1호선, 금정 4호선) 이름이 같은 줄을 한 역으로
묶는다. 이름이 같아도 떨어진 다른 역(split), 이름이 달라도 같은 역(merge)은
manual 파일에 적은 대로 따른다.
"""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from app.config import settings
from app.sources.seoul_openapi import fetch_all_stations

KST = ZoneInfo("Asia/Seoul")
BACKEND = Path(__file__).resolve().parent.parent
SHARED = BACKEND.parent / "shared"
MANUAL = SHARED / "stations.manual.json"
OUT = SHARED / "stations.json"


def entries(d: dict) -> dict:
    """'_'로 시작하는 설명 키를 뺀 항목."""
    return {k: v for k, v in d.items() if not k.startswith("_")}


def build(rows: list[dict], manual: dict, generated_on: str) -> dict:
    lines = entries(manual["lines"])
    names = entries(manual.get("names", {}))
    merge = entries(manual.get("merge", {}))
    split = entries(manual.get("split", {}))

    unknown = sorted({r["LINE_NUM"] for r in rows} - lines.keys())
    if unknown:
        raise SystemExit(f"manual 파일에 없는 노선: {unknown}. stations.manual.json 의 lines 에 적고 다시 돌려 주세요.")
    have = {r["STATION_NM"] for r in rows}
    missing = sorted(({n for ns in merge.values() for n in ns} | split.keys()) - have)
    if missing:
        raise SystemExit(f"manual 파일의 merge·split 에 적었지만 역 목록에 없는 이름: {missing}")

    merged_into = {n: shown for shown, ns in merge.items() for n in ns}
    order = {code: i for i, code in enumerate(lines)}

    # 역 하나 = (보여 줄 이름, split 묶음 번호)
    groups: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for r in rows:
        raw = r["STATION_NM"]
        shown = merged_into.get(raw) or names.get(raw, raw)
        part = 0
        if raw in split:
            part = next((i for i, g in enumerate(split[raw]) if r["LINE_NUM"] in g), -1)
            if part < 0:
                raise SystemExit(f"split '{raw}' 에 {r['LINE_NUM']} 이 어느 묶음에도 없습니다.")
        groups[(shown, part)].append(r)

    stations = []
    for (shown, part), rs in groups.items():
        rs.sort(key=lambda r: order[r["LINE_NUM"]])
        line_ids = [lines[r["LINE_NUM"]]["id"] for r in rs]
        raw_names = sorted({r["STATION_NM"] for r in rs})
        search = [shown] + [n for n in raw_names if n != shown]
        stations.append(
            {
                "id": shown if shown not in split else f"{shown}@{'+'.join(line_ids)}",
                "name": shown,
                "search": search,
                "lines": [{"line": lines[r["LINE_NUM"]]["id"], "code": r["STATION_CD"]} for r in rs],
            }
        )
    stations.sort(key=lambda s: (s["name"], s["id"]))

    return {
        "_comment": "생성 파일이라 손으로 고치지 않는다. backend/scripts/build_stations.py 로 다시 만든다.",
        "generated_on": generated_on,
        "lines": [{"code": code, **v} for code, v in lines.items()],
        "stations": stations,
    }


def dump(data: dict) -> str:
    """노선·역 하나를 한 줄에 써서 다시 만들었을 때 바뀐 역만 diff에 보이게."""

    def one(v: object) -> str:
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))

    head = ",\n".join(f" {one(k)}: {one(data[k])}" for k in ("_comment", "generated_on"))
    lines = ",\n".join(f"  {one(x)}" for x in data["lines"])
    stations = ",\n".join(f"  {one(x)}" for x in data["stations"])
    return f'{{\n{head},\n "lines": [\n{lines}\n ],\n "stations": [\n{stations}\n ]\n}}\n'


async def main() -> None:
    if not settings.seoul_openapi_key:
        raise SystemExit("backend/.env 에 SEOUL_OPENAPI_KEY 를 넣어 주세요.")
    manual = json.loads(MANUAL.read_text())
    async with httpx.AsyncClient(timeout=30) as client:
        rows = await fetch_all_stations(client)

    data = build(rows, manual, datetime.now(KST).date().isoformat())
    OUT.write_text(dump(data))

    st = data["stations"]
    line_name = {x["id"]: x["name"] for x in data["lines"]}
    per_line: dict[str, int] = defaultdict(int)
    for s in st:
        for x in s["lines"]:
            per_line[x["line"]] += 1
    multi = sorted((s for s in st if len(s["lines"]) > 1), key=lambda s: -len(s["lines"]))
    print(f"역 목록 {len(rows)}줄 → 역 {len(st)}개 (두 노선 이상 서는 역 {len(multi)}개)")
    print(f"저장: {OUT.relative_to(BACKEND.parent)} ({OUT.stat().st_size // 1024}KB)")
    print("노선별 역 수: " + ", ".join(f"{x['name']} {per_line[x['id']]}" for x in data["lines"]))
    print("노선이 가장 많은 역: " + ", ".join(f"{s['name']}({len(s['lines'])})" for s in multi[:5]))
    for s in st:
        if len(s["search"]) > 1 or "@" in s["id"]:
            print(f"  손으로 정한 역: {s['id']} — 찾는 이름 {s['search']}, 노선 {[line_name[x['line']] for x in s['lines']]}")


if __name__ == "__main__":
    asyncio.run(main())
