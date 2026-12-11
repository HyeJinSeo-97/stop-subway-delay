"""녹화 분석 스크립트.

record_positions.py로 녹화한 위치 API 응답을 시간표와 맞춰 보고, 설계서의 가정을 확인한다.

    uv run python scripts/analyze_recordings.py                    # 녹화한 모든 날짜
    uv run python scripts/analyze_recordings.py 2026-12-10         # 특정 날짜만
    uv run python scripts/analyze_recordings.py --status           # 상황 문장 단계만
    uv run python scripts/analyze_recordings.py --train 0422 2026-12-10   # 한 열차의 역별 지연

확인하는 것
  1. 신선도: 받은 시각 - recptnDt, 새 정보를 우리가 아는 데 걸리는 시간
  2. 갱신 간격: 같은 열차의 recptnDt가 바뀌는 간격
  3. 역 이동: 연속 관측 사이 역 수, 역마다 진입·도착·출발이 보인 비율
  4. 시간표 맞추기: 열차번호·방향으로 시간표를 찾은 비율, 행선지 다름, 도착 기준 지연
  5. 상황 문장: shared/delay-tiers.json의 lineStatus 규칙으로 스냅샷마다 단계를 매긴 분포

필요한 파일
  - data/recordings/<호선>/<날짜>.jsonl.gz   (record_positions.py)
  - data/api-check/<노선>/timetable_weekday.json (check_api_data.py)
  - ../shared/lines/line1.json, ../shared/delay-tiers.json
지금은 1호선 평일 시간표만 맞춘다.
"""

from __future__ import annotations

import argparse
import gzip
import json
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
SHARED = BACKEND.parent / "shared"
REC_DIR = BACKEND / "data" / "recordings" / "1호선"
TIMETABLE = BACKEND / "data" / "api-check" / "01호선" / "timetable_weekday.json"
LINE_FILE = SHARED / "lines" / "line1.json"
TIERS_FILE = SHARED / "delay-tiers.json"

STATUS = {"0": "진입", "1": "도착", "2": "출발", "3": "전역출발"}
GAP_SEC = 60  # 스냅샷 사이가 이보다 벌어지면 다른 녹화 시간대로 본다
RECENT_ARRIVALS = 3  # 열차 지연 = 최근 도착 몇 개 역의 평균인지 (설계서 데이터 표)


# ── 작은 도구 ──


def secs(hms: str) -> int | None:
    """'HH:MM:SS' → 초. 시간표의 '00:00:00'은 빈 값(급행 통과역 도착 등)이라 None."""
    if not hms or hms == "00:00:00":
        return None
    h, m, s = map(int, hms.split(":"))
    return h * 3600 + m * 60 + s


def tod(dt: datetime) -> int:
    """하루 중 초."""
    return dt.hour * 3600 + dt.minute * 60 + dt.second


def pct(xs, ps=(5, 25, 50, 75, 90, 95, 99)) -> str:
    xs = sorted(xs)
    if not xs:
        return "없음"
    body = " ".join(f"p{p}={xs[min(len(xs) - 1, int(len(xs) * p / 100))]}" for p in ps)
    return f"{body} min={xs[0]} max={xs[-1]} n={len(xs)}"


def hhmm(sec: int) -> str:
    return f"{sec // 3600 % 24:02}:{sec % 3600 // 60:02}"


def inout_of(row: dict) -> str:
    """위치 API updnLine(0 상행, 1 하행) → 시간표 INOUT_TAG(1 상행, 2 하행)."""
    return "1" if row["updnLine"] == "0" else "2"


# ── 노선 ──


class Line:
    def __init__(self, data: dict):
        self.aliases: dict[str, str] = data["aliases"]
        name_of = {s["id"]: s["name"] for s in data["stations"]}
        self.adj: dict[str, set[str]] = defaultdict(set)
        for seg in data["segments"]:
            a, b = name_of[seg["from"]], name_of[seg["to"]]
            self.adj[a].add(b)
            self.adj[b].add(a)
        self.section_of = {name_of[i]: sec["name"] for sec in data["sections"] for i in sec["stations"]}

    def name(self, api_name: str) -> str:
        return self.aliases.get(api_name, api_name)

    def dist(self, a: str, b: str) -> int | None:
        """두 역 사이 역 수 (너비 우선 탐색)."""
        if a == b:
            return 0
        seen, frontier, d = {a}, [a], 0
        while frontier:
            d += 1
            nxt = []
            for x in frontier:
                for y in self.adj[x]:
                    if y == b:
                        return d
                    if y not in seen:
                        seen.add(y)
                        nxt.append(y)
            frontier = nxt
        return None


# ── 시간표: (열차번호 숫자, 방향) → 역별 (도착, 출발) ──


@dataclass
class Timetable:
    stops: dict[tuple[int, str], dict[str, tuple[int | None, int | None]]]
    dest: dict[tuple[int, str], str]
    origin: dict[tuple[int, str], str]

    @classmethod
    def load(cls, path: Path) -> "Timetable":
        stops, dest, origin = defaultdict(dict), {}, {}
        for rows in json.loads(path.read_text()).values():
            for r in rows:
                key = (int("".join(c for c in r["TRAIN_NO"] if c.isdigit())), r["INOUT_TAG"])
                stops[key][r["STATION_NM"]] = (secs(r["ARRIVETIME"]), secs(r["LEFTTIME"]))
                dest[key] = r["SUBWAYENAME"]
                if r["STATION_CD"] == r["ORIGINSTATION"]:
                    origin[key] = r["STATION_NM"]
        return cls(stops, dest, origin)

    def key_of(self, row: dict) -> tuple[int, str] | None:
        key = (int(row["trainNo"]), inout_of(row))
        return key if key in self.stops else None


# ── 녹화 읽기 ──


def load_snapshots(day: str) -> list[tuple[datetime, list[dict]]]:
    """한 날짜의 스냅샷 목록. 같은 열차가 여러 줄이면 recptnDt가 가장 늦은 줄만 남긴다."""
    snaps = []
    with gzip.open(REC_DIR / f"{day}.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            body = rec.get("body")
            if not isinstance(body, dict):
                continue
            fetched = datetime.fromisoformat(rec["fetched_at"]).replace(tzinfo=None)
            latest: dict[str, dict] = {}
            for r in body.get("realtimePositionList") or []:
                if r["trainNo"] not in latest or r["recptnDt"] > latest[r["trainNo"]]["recptnDt"]:
                    latest[r["trainNo"]] = r
            snaps.append((fetched, list(latest.values())))
    return snaps


def recorded_days() -> list[str]:
    return sorted(p.name.split(".")[0] for p in REC_DIR.glob("*.jsonl.gz"))


# ── 1~4. 전체 분석 ──


def trajectories(snaps):
    """열차별 관측 목록 (녹화 시간대가 바뀌면 다른 궤적). 위치·상태·recptnDt가 바뀐 관측만 남긴다.
    두 번째 값: 새 이벤트를 처음 본 시각 - recptnDt(초) 목록."""
    traj = defaultdict(list)
    first_seen = []
    part, prev = 0, None
    for fetched, rows in snaps:
        if prev and (fetched - prev).total_seconds() > GAP_SEC:
            part += 1
        prev = fetched
        for r in rows:
            t = traj[(r["trainNo"], part)]
            if t and t[-1][1]["recptnDt"] != r["recptnDt"]:
                first_seen.append(int((fetched - datetime.fromisoformat(r["recptnDt"])).total_seconds()))
            sig = (r["recptnDt"], r["statnNm"], r["trainSttus"])
            if not t or (t[-1][1]["recptnDt"], t[-1][1]["statnNm"], t[-1][1]["trainSttus"]) != sig:
                t.append((fetched, r))
    return traj, first_seen


def report_freshness(snaps, traj, first_seen):
    lag = [
        int((fetched - datetime.fromisoformat(r["recptnDt"])).total_seconds())
        for fetched, rows in snaps
        for r in rows
    ]
    print(f"[1] 받은 시각 - recptnDt(초): {pct(lag)}")
    print(f"    음수(미래 시각) {sum(x < 0 for x in lag)}건, 5분 넘음 {sum(x > 300 for x in lag)}건")
    print(f"    새 이벤트를 처음 본 시각 - recptnDt(초) = 우리가 알게 되는 늦음: {pct(first_seen)}")

    upd = []
    for t in traj.values():
        for (_, a), (_, b) in zip(t, t[1:]):
            d = (datetime.fromisoformat(b["recptnDt"]) - datetime.fromisoformat(a["recptnDt"])).total_seconds()
            if d > 0:
                upd.append(int(d))
    print(f"[2] 같은 열차 recptnDt 갱신 간격(초): {pct(upd)}")


def report_movement(line: Line, traj):
    jumps, jumps_express, unknown = Counter(), Counter(), Counter()
    visits, has, combos = 0, Counter(), Counter()
    for t in traj.values():
        stations = []  # [역, {상태}, 급행]
        for _, r in t:
            nm = line.name(r["statnNm"])
            if nm not in line.adj:
                unknown[nm] += 1
                continue
            if stations and stations[-1][0] == nm:
                stations[-1][1].add(r["trainSttus"])
            else:
                stations.append((nm, {r["trainSttus"]}, r["directAt"]))
        for (a, _, express), (b, _, _) in zip(stations, stations[1:]):
            d = line.dist(a, b)
            (jumps_express if express == "1" else jumps)[d if d is None or d < 4 else "4+"] += 1
        # 처음·마지막 역은 녹화 경계에 걸려 상태가 잘릴 수 있어 뺀다
        for _, sts, express in stations[1:-1]:
            if express == "1":
                continue
            visits += 1
            has.update(sts)
            combos["+".join(STATUS[s] for s in sorted(sts))] += 1
    print(f"[3] 연속 관측 사이 역 수 (일반): {dict(sorted(jumps.items(), key=str))}")
    print(f"    급행: {dict(sorted(jumps_express.items(), key=str))}")
    if unknown:
        print(f"    노선에 없는 역 이름: {dict(unknown)}")
    if visits:
        print(f"    역 방문 {visits}회(일반, 처음·끝 제외) 중 상태가 보인 비율:")
        for s in "3012":
            print(f"      {STATUS[s]}({s}): {has[s] / visits:.1%}")
        print(f"    상태 조합 상위: {combos.most_common(6)}")


def report_timetable(line: Line, tt: Timetable, traj):
    matched, wrong_dir, unmatched, dest_bad = set(), set(), set(), []
    arr_delays, origin_wait, per_train = [], [], {}
    by_hour = defaultdict(list)
    for (tno, _), t in traj.items():
        last = t[-1][1]
        key = tt.key_of(last)
        if key is None:
            other = (int(tno), "2" if inout_of(last) == "1" else "1")
            (wrong_dir if other in tt.stops else unmatched).add(tno)
            continue
        matched.add(tno)
        if line.name(tt.dest[key]) != line.name(last["statnTnm"]):
            dest_bad.append((tno, line.name(last["statnTnm"]), tt.dest[key]))
        mine, seen = [], set()
        for _, r in t:
            nm = line.name(r["statnNm"])
            if r["trainSttus"] != "1" or nm in seen or nm not in tt.stops[key]:
                continue
            seen.add(nm)
            arr, dep = tt.stops[key][nm]
            at = tod(datetime.fromisoformat(r["recptnDt"]))
            if nm == tt.origin.get(key):
                if dep:
                    origin_wait.append(at - dep)
            elif arr or dep:
                d = at - (arr or dep)
                arr_delays.append(d)
                mine.append(d)
                by_hour[(at // 3600, line.section_of.get(nm, "?"))].append(d)
        if mine:
            per_train[tno] = mine

    total = len({k[0] for k in traj})
    print(f"[4] 열차 {total}대: 시간표에 있음 {len(matched)} ({len(matched) / total:.1%}), "
          f"방향만 다름 {len(wrong_dir)}, 없음 {len(unmatched)}")
    if unmatched:
        print(f"    없는 번호: {sorted(unmatched)}")
    print(f"    행선지 다름(운행 변경): {len(dest_bad)}건 {dest_bad[:10]}")
    print(f"    도착 관측 - 시간표(초): {pct(arr_delays)}")
    print(f"    출발역에서 '도착'으로 보인 시각 - 시간표 출발(초): {pct(origin_wait)}")
    print("    시·구간별 도착 지연 중앙값(초) / 건수:")
    for h, sec in sorted(by_hour):
        v = by_hour[(h, sec)]
        print(f"      {h:02}시 {sec}: {int(statistics.median(v))} / {len(v)}")
    med = {k: statistics.median(v) for k, v in per_train.items()}
    print(f"    열차별 지연 중앙값(초): {pct(sorted(med.values()))}")
    print(f"    지연 큰 열차: {[(k, int(m)) for k, m in sorted(med.items(), key=lambda x: -x[1])[:5]]}")


# ── 5. 상황 문장 ──


def train_delays(line: Line, tt: Timetable, snaps):
    """스냅샷마다 [(열차번호, 역, 지연 분)]. 지연 = 최근 도착 RECENT_ARRIVALS개 역 평균.
    출발역 도착과 행선지가 시간표와 다른 열차(운행 변경)는 뺀다. 지연을 아직 모르는 열차도 뺀다."""
    hist, seen = defaultdict(list), set()
    for fetched, rows in snaps:
        cur = []
        for r in rows:
            key = tt.key_of(r)
            if key is None or line.name(tt.dest[key]) != line.name(r["statnTnm"]):
                continue
            nm = line.name(r["statnNm"])
            if r["trainSttus"] == "1" and nm in tt.stops[key] and nm != tt.origin.get(key):
                arr, dep = tt.stops[key][nm]
                if (arr or dep) and (key, nm) not in seen:
                    seen.add((key, nm))
                    hist[key].append(tod(datetime.fromisoformat(r["recptnDt"])) - (arr or dep))
            if hist[key]:
                cur.append((r["trainNo"], nm, statistics.mean(hist[key][-RECENT_ARRIVALS:]) / 60))
        yield fetched, cur


def status_level(rule: dict, delays_min: list[float]) -> str:
    """lineStatus 규칙: lateMinutes 이상 늦은 열차 비율이 넘는 가장 높은 단계."""
    share = sum(d >= rule["lateMinutes"] for d in delays_min) / len(delays_min)
    level = rule["levels"][0]["id"]
    for lv in rule["levels"]:
        if share >= lv["minShare"]:
            level = lv["id"]
    return level


def report_status(line: Line, tt: Timetable, rule: dict, day: str, snaps):
    ids = [lv["id"] for lv in rule["levels"]]
    worst_rule = Counter()  # 비교용: 가장 늦은 열차 한 대 기준(0~4 / 5~9 / 10+)
    levels, by_hour, shares = Counter(), defaultdict(Counter), []
    for fetched, cur in train_delays(line, tt, snaps):
        if not cur:
            continue
        ds = [d for _, _, d in cur]
        lv = status_level(rule, ds)
        levels[lv] += 1
        by_hour[fetched.hour][lv] += 1
        shares.append(sum(d >= rule["lateMinutes"] for d in ds) / len(ds))
        w = max(ds)
        worst_rule["0~4분" if w < 5 else "5~9분" if w < 10 else "10분+"] += 1
    n = sum(levels.values())
    if not n:
        return
    print(f"[5] 상황 문장 ({rule['lateMinutes']}분 이상 늦은 열차 비율, 스냅샷 {n}개)")
    print("    단계: " + ", ".join(f"{i} {levels[i] / n:.0%}" for i in ids))
    xs = sorted(shares)
    print(f"    늦은 열차 비율: 10% 시점 {xs[len(xs) // 10]:.0%}, 중간 {xs[len(xs) // 2]:.0%}, "
          f"90% 시점 {xs[len(xs) * 9 // 10]:.0%}, 최대 {xs[-1]:.0%}")
    for h in sorted(by_hour):
        c = by_hour[h]
        s = sum(c.values())
        print(f"      {h:02}시: " + "  ".join(f"{i} {c[i] / s:4.0%}" for i in ids))
    print("    (비교) 가장 늦은 열차 한 대 기준: " + ", ".join(f"{k} {worst_rule[k] / n:.0%}" for k in ["0~4분", "5~9분", "10분+"]))


# ── 한 열차 ──


def report_train(line: Line, tt: Timetable, day: str, tno: str):
    seen, out, key = set(), [], None
    for _, rows in load_snapshots(day):
        for r in rows:
            if r["trainNo"] != tno or r["trainSttus"] != "1":
                continue
            nm = line.name(r["statnNm"])
            key = tt.key_of(r)
            if nm in seen or key is None:
                continue
            seen.add(nm)
            arr, dep = tt.stops[key].get(nm, (None, None))
            sch = arr or dep
            at = tod(datetime.fromisoformat(r["recptnDt"]))
            mark = "(출발역)" if nm == tt.origin.get(key) else ""
            out.append(f"{nm}{mark} {hhmm(at)} 시간표 {hhmm(sch)} {(at - sch) / 60:+.0f}분" if sch else f"{nm} {hhmm(at)} 시간표 없음")
    if not out:
        print(f"{day} {tno}: 도착 관측 없음")
        return
    print(f"{day} {tno} (시간표 행선지 {tt.dest[key]})")
    for s in out:
        print(f"  {s}")


def main() -> None:
    ap = argparse.ArgumentParser(description="녹화한 위치 API 응답 분석")
    ap.add_argument("days", nargs="*", help="날짜 (예: 2026-12-10). 없으면 녹화한 모든 날짜")
    ap.add_argument("--status", action="store_true", help="상황 문장 단계만")
    ap.add_argument("--train", metavar="열차번호", help="한 열차의 역별 도착과 지연 (날짜 하나 필요)")
    args = ap.parse_args()

    line = Line(json.loads(LINE_FILE.read_text()))
    tt = Timetable.load(TIMETABLE)
    rule = json.loads(TIERS_FILE.read_text())["lineStatus"]
    days = args.days or recorded_days()

    if args.train:
        if len(days) != 1:
            ap.error("--train은 날짜를 하나 적어야 합니다")
        report_train(line, tt, days[0], args.train)
        return

    for day in days:
        snaps = load_snapshots(day)
        print(f"\n════ {day}: 스냅샷 {len(snaps)}개, {snaps[0][0]:%H:%M:%S} ~ {snaps[-1][0]:%H:%M:%S}")
        if not args.status:
            traj, first_seen = trajectories(snaps)
            report_freshness(snaps, traj, first_seen)
            report_movement(line, traj)
            report_timetable(line, tt, traj)
        report_status(line, tt, rule, day, snaps)


if __name__ == "__main__":
    main()
