"""노선 JSON 만들기 (I/O 없는 계산).

입력: 역 목록 API 행, 시간표 API 행, 손으로 적은 파일(lineN.manual.json), 관찰한 실시간 역 ID.
출력: shared/lines/lineN.json 에 쓸 dict.

방법
- 역 순서와 분기: 일반 열차(EXPRESS_YN=G)가 연달아 서는 두 역을 이웃으로 본다.
  모든 일반 열차의 이웃 관계를 합치면 노선이 나무 모양으로 나온다(분기 역은 이웃이 3개 이상).
- 역 사이 운행 시간: 같은 열차의 '앞 역 출발 → 다음 역 도착' 시간의 중간값, 방향별로.
- 방향: 위쪽 끝(main.top, 1호선은 연천)으로 가는 쪽이 상행(up), 반대가 하행(down).
"""

from __future__ import annotations

import re
import statistics
from collections import defaultdict, deque
from dataclasses import dataclass

SCHEMA_VERSION = 1


class LineBuildError(ValueError):
    pass


@dataclass(frozen=True)
class Stop:
    name: str
    arrive: int | None  # 운행일 기준 초 (24시 넘으면 그대로 큼)
    depart: int | None
    express: bool

    @property
    def time(self) -> int:
        t = self.depart if self.depart is not None else self.arrive
        assert t is not None
        return t


def to_seconds(hms: str) -> int | None:
    """'HH:MM:SS' -> 초. 시간표는 자정 넘은 시각을 24·25시로 적어 주므로 그대로 더한다. '00:00:00'은 없음."""
    if not hms or hms == "00:00:00":
        return None
    h, m, s = (int(x) for x in hms.split(":"))
    return h * 3600 + m * 60 + s


def trips_from_timetable(rows: list[dict]) -> list[list[Stop]]:
    """시간표 행을 열차(열차번호 + 방향)별 정차 목록으로, 시각 순서대로."""
    by_train: dict[tuple[str, str], list[Stop]] = defaultdict(list)
    for r in rows:
        arrive, depart = to_seconds(r["ARRIVETIME"]), to_seconds(r["LEFTTIME"])
        if arrive is None and depart is None:
            continue
        by_train[(r["TRAIN_NO"], r["INOUT_TAG"])].append(
            Stop(r["STATION_NM"], arrive, depart, r.get("EXPRESS_YN") != "G")
        )
    trips = []
    for stops in by_train.values():
        stops.sort(key=lambda s: s.time)
        trips.append(stops)
    return trips


def adjacency(trips: list[list[Stop]]) -> dict[str, set[str]]:
    adj: dict[str, set[str]] = defaultdict(set)
    for stops in trips:
        if any(s.express for s in stops):
            continue
        for a, b in zip(stops, stops[1:]):
            if a.name != b.name:
                adj[a.name].add(b.name)
                adj[b.name].add(a.name)
    return adj


def run_samples(trips: list[list[Stop]]) -> dict[tuple[str, str], list[int]]:
    """(앞 역, 다음 역) -> 앞 역 출발부터 다음 역 도착까지 걸린 초 목록. 일반 열차만."""
    samples: dict[tuple[str, str], list[int]] = defaultdict(list)
    for stops in trips:
        if any(s.express for s in stops):
            continue
        for a, b in zip(stops, stops[1:]):
            if a.depart is not None and b.arrive is not None and b.arrive > a.depart:
                samples[(a.name, b.name)].append(b.arrive - a.depart)
    return samples


def tree_from(adj: dict[str, set[str]], top: str) -> tuple[dict[str, str | None], dict[str, list[str]]]:
    """위쪽 끝에서 시작해 부모·자식 관계를 만든다. 고리가 있거나 끊겨 있으면 오류."""
    edges = sum(len(v) for v in adj.values()) // 2
    if edges != len(adj) - 1:
        raise LineBuildError(f"노선이 나무 모양이 아닙니다: 역 {len(adj)}개, 이웃 관계 {edges}개")
    if top not in adj:
        raise LineBuildError(f"위쪽 끝 역 '{top}'이 시간표에 없습니다")
    parent: dict[str, str | None] = {top: None}
    children: dict[str, list[str]] = defaultdict(list)
    queue = deque([top])
    while queue:
        node = queue.popleft()
        for nxt in sorted(adj[node]):
            if nxt not in parent:
                parent[nxt] = node
                children[node].append(nxt)
                queue.append(nxt)
    if len(parent) != len(adj):
        raise LineBuildError(f"끊긴 역이 있습니다: {sorted(set(adj) - set(parent))}")
    return parent, children


def path_up(parent: dict[str, str | None], node: str) -> list[str]:
    """node에서 위쪽 끝까지 (node 포함)."""
    out = [node]
    while (p := parent[out[-1]]) is not None:
        out.append(p)
    return out


def path_between(parent: dict[str, str | None], a: str, b: str) -> list[str]:
    """나무에서 a부터 b까지의 역 목록 (양 끝 포함)."""
    up_a, up_b = path_up(parent, a), path_up(parent, b)
    common = next(n for n in up_a if n in set(up_b))
    return up_a[: up_a.index(common) + 1] + list(reversed(up_b[: up_b.index(common)]))


def build_line(
    *,
    manual: dict,
    line_stations: list[dict],
    all_stations: list[dict],
    timetable: list[dict],
    timetable_day: str,
    realtime_ids: dict[str, str],
    generated_on: str,
) -> dict:
    line = manual["line"]
    by_name = {s["STATION_NM"]: s for s in line_stations if s["LINE_NUM"] == line["line_num"]}
    trips = trips_from_timetable(timetable)
    adj = adjacency(trips)

    missing = sorted(set(by_name) - set(adj))
    extra = sorted(set(adj) - set(by_name))
    if missing or extra:
        raise LineBuildError(f"역 목록과 시간표가 다릅니다. 시간표에 없음: {missing}, 역 목록에 없음: {extra}")

    top, bottom = manual["main"]["top"], manual["main"]["bottom"]
    parent, children = tree_from(adj, top)
    leaves = sorted(n for n in adj if not children.get(n) and n != top)
    if bottom not in leaves:
        raise LineBuildError(f"아래쪽 끝 '{bottom}'이 끝 역이 아닙니다. 끝 역: {leaves}")

    # 본선과 지선
    main = list(reversed(path_up(parent, bottom)))
    on_line = set(main)
    branches = [{"id": "main", "name": "본선", "style": "main", "from": None, "stations": main}]
    unknown_leaves = [leaf for leaf in leaves if leaf != bottom and leaf not in manual["branches"]]
    if unknown_leaves:
        raise LineBuildError(f"손으로 적은 파일에 없는 지선 끝 역: {unknown_leaves}")
    for leaf in sorted((x for x in leaves if x != bottom), key=lambda x: len(path_up(parent, x))):
        up = path_up(parent, leaf)
        junction_at = next(i for i, n in enumerate(up) if n in on_line)
        stations = list(reversed(up[:junction_at]))
        meta = manual["branches"][leaf]
        branches.append({"id": meta["id"], "name": meta["name"], "style": meta["style"], "from": up[junction_at], "stations": stations})
        on_line.update(stations)

    # 역 사이 운행 시간 (부모 = 위쪽 역)
    samples = run_samples(trips)
    segments = []
    for child, par in sorted(parent.items(), key=lambda x: len(path_up(parent, x[0]))):
        if par is None:
            continue
        down, up = samples.get((par, child), []), samples.get((child, par), [])
        segments.append({
            "from": par,
            "to": child,
            "run_seconds": {
                "down": round(statistics.median(down)) if down else None,
                "up": round(statistics.median(up)) if up else None,
            },
            "samples": {"down": len(down), "up": len(up)},
        })

    # 구간 요약 묶음
    sections, assigned = [], defaultdict(list)
    for sec in manual["sections"]:
        names: list[str] = []
        for a, b in sec["ranges"]:
            for n in (a, b):
                if n not in adj:
                    raise LineBuildError(f"구간 '{sec['name']}'의 역 '{n}'이 노선에 없습니다")
            names += [n for n in path_between(parent, a, b) if n not in names]
        for n in names:
            assigned[n].append(sec["name"])
        sections.append({"id": sec["id"], "name": sec["name"], "stations": names})
    unassigned = sorted(n for n in adj if n not in assigned)
    doubled = {n: v for n, v in assigned.items() if len(v) > 1}
    if unassigned or doubled:
        raise LineBuildError(f"구간 묶음 오류. 빠진 역: {unassigned}, 두 구간에 든 역: {doubled}")

    # 역 정보
    operators = manual["operators"]
    metro = set(operators["seoul_metro"])
    for n in metro:
        if n not in adj:
            raise LineBuildError(f"운영 기관 목록의 역 '{n}'이 노선에 없습니다")
    other_lines: dict[str, set[str]] = defaultdict(set)
    for s in all_stations:
        if s["LINE_NUM"] != line["line_num"]:
            other_lines[s["STATION_NM"]].add(s["LINE_NUM"])
    terminals = {r["SUBWAYENAME"] for r in timetable}
    order = [n for b in branches for n in b["stations"]]
    stations = []
    for n in order:
        s = by_name[n]
        stations.append({
            "id": s["STATION_CD"],
            "name": n,
            "fr_code": s["FR_CODE"],
            "operator": "seoul_metro" if n in metro else operators["default"],
            "transfers": sorted(other_lines.get(n, ())),
            "terminal": n in terminals,
            "junction": len(adj[n]) >= 3,
            "realtime_id": realtime_ids.get(n),
        })

    ids = {n: by_name[n]["STATION_CD"] for n in adj}
    return {
        "version": SCHEMA_VERSION,
        "line": line,
        "generated": {
            "on": generated_on,
            "timetable_day": timetable_day,
            "source": "서울 열린데이터광장 SearchSTNBySubwayLineInfo, SearchSTNTimeTableByIDService",
            "by": "backend/scripts/build_line_json.py",
        },
        "directions": {
            "up": f"상행: {top} 쪽. 시간표 INOUT_TAG 1, 위치 API updnLine 0",
            "down": "하행: 그 반대. 시간표 INOUT_TAG 2, 위치 API updnLine 1",
        },
        "operators": operators["names"],
        "aliases": manual.get("aliases", {}),
        "stations": stations,
        "branches": [{**b, "from": ids[b["from"]] if b["from"] else None, "stations": [ids[n] for n in b["stations"]]} for b in branches],
        "segments": [{**seg, "from": ids[seg["from"]], "to": ids[seg["to"]]} for seg in segments],
        "sections": [{**sec, "stations": [ids[n] for n in sec["stations"]]} for sec in sections],
    }


def check_trips_follow_line(line_json: dict, timetable: list[dict]) -> list[str]:
    """시간표의 모든 열차(급행 포함)가 노선을 따라 한 방향으로만 가는지. 문제 목록을 돌려준다."""
    name_of = {s["id"]: s["name"] for s in line_json["stations"]}
    parent: dict[str, str | None] = {}
    for seg in line_json["segments"]:
        parent[name_of[seg["to"]]] = name_of[seg["from"]]
    top = next(n for n in name_of.values() if n not in parent)
    parent[top] = None
    depth = {n: len(path_up(parent, n)) for n in parent}

    problems = []
    for stops in trips_from_timetable(timetable):
        names = [s.name for s in stops]
        for a, b in zip(names, names[1:]):
            path = path_between(parent, a, b)
            # 한 열차가 두 역 사이에서 위로 갔다가 다시 내려오면(다른 지선으로 건너감) 이상한 경로
            depths = [depth[n] for n in path]
            turns = sum(1 for x, y, z in zip(depths, depths[1:], depths[2:]) if (y - x) * (z - y) < 0)
            if turns:
                problems.append(f"{a} → {b}: 노선을 벗어난 경로")
        # 한 열차는 계속 같은 방향(위 또는 아래)으로 가야 한다
        full = [depth[n] for n in names]
        if len(full) > 2 and not (all(x <= y for x, y in zip(full, full[1:])) or all(x >= y for x, y in zip(full, full[1:]))):
            # 지선에서 본선으로 들어가는 열차(예: 인천 → 구로 → 서울역)는 위로만 가므로 통과한다
            problems.append(f"{names[0]} → {names[-1]}: 방향이 바뀌는 열차")
    return sorted(set(problems))


def realtime_ids_from_positions(rows: list[dict], aliases: dict[str, str]) -> dict[str, str]:
    """위치 API 행에서 역 이름 -> 실시간 역 ID (statnId). 현재 역과 종착역 모두 쓴다."""
    out: dict[str, str] = {}
    for r in rows:
        for name, sid in ((r.get("statnNm"), r.get("statnId")), (r.get("statnTnm"), r.get("statnTid"))):
            if name and sid and re.fullmatch(r"\d{10}", sid):
                out[aliases.get(name, name)] = sid
    return out
