"""탈 열차 찾기 (I/O 없는 계산).

입력: 시간표 파일의 하루치 열차 목록(build.py가 만든 것), 출발역·도착역 코드, 지금 시각(초).
출력: 바로 가는 열차(Ride) 목록. 결과 화면 캐러셀의 '지금 탈 열차'와 앞뒤 열차가 된다.

03: 경유역과 같은 호선 안에서 한 번 갈아타기(Journey, journeys)를 더함.
지연은 아직 넣지 않는다(시간표 그대로, 07에서 더함).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

DAY_START = 4 * 3600  # 운행일 경계: 새벽 4시 전은 전날 운행일(막차가 25시대까지 있음)
PAST_WINDOW = 3600  # 이미 떠난 열차는 지난 1시간 안의 것만
AHEAD_WINDOW = 3 * 3600  # 앞으로 3시간 안에 떠나는 열차까지
WALK = 3 * 60  # 같은 역에서 갈아타는 데 잡는 시간(계단·승강장 이동). 역마다 다르지만 우선 한 값


@dataclass(frozen=True)
class Ride:
    """출발역에서 도착역까지 갈아타지 않고 가는 열차 하나."""

    train_no: str
    direction: str  # "up" 상행, "down" 하행
    express: bool
    destination: str  # 행선지(이 열차의 종착역)
    depart: int  # 출발역을 떠나는 시각(초)
    arrive: int  # 도착역에 닿는 시각(초)
    board: int  # 열차 정차 목록에서 출발역의 순번
    alight: int  # 도착역의 순번

    @property
    def duration(self) -> int:
        """걸리는 시간(초)."""
        return self.arrive - self.depart


def stop_index(train: dict, code: str) -> int | None:
    """열차가 그 역에 서면 정차 목록의 순번. 서지 않고 지나가거나 아예 안 가면 None."""
    for i, s in enumerate(train["stops"]):
        if s["station"] == code:
            return i if s["stop"] else None
    return None


def direct_rides(trains: list[dict], from_code: str, to_code: str) -> list[Ride]:
    """출발역과 도착역에 모두 서고, 출발역을 먼저 지나는 열차. 떠나는 시각 순서."""
    rides = []
    for t in trains:
        i = stop_index(t, from_code)
        j = stop_index(t, to_code)
        if i is None or j is None or i >= j:  # 한쪽에 안 서거나, 반대 방향
            continue
        depart = t["stops"][i]["depart"]
        arrive = t["stops"][j]["arrive"]
        if depart is None or arrive is None:  # i < j라 생기지 않지만, 데이터가 이상할 때 대비
            continue
        rides.append(Ride(t["train_no"], t["direction"], t["express"], t["destination"], depart, arrive, i, j))
    rides.sort(key=lambda r: r.depart)
    return rides


def drop_overtaken[T: (Ride, Journey)](rides: list[T]) -> list[T]:
    """더 늦게 떠나도 더 일찍(또는 같이) 닿는 열차가 있으면, 먼저 떠나는 느린 열차는 뺀다.

    예: 8시 50분 일반(9시 20분 도착)은 8시 52분 급행(9시 13분 도착)에 따라잡히므로 뺀다.
    남은 목록은 떠나는 시각과 닿는 시각이 함께 늘어난다.
    """
    keep = []
    for r in rides:
        beaten = any(
            o is not r
            and o.depart >= r.depart
            and o.arrive <= r.arrive
            and (o.depart > r.depart or o.arrive < r.arrive)
            for o in rides
        )
        if not beaten:
            keep.append(r)
    return keep


def around[T: (Ride, Journey)](
    rides: list[T], now: int, past_window: int = PAST_WINDOW, ahead_window: int = AHEAD_WINDOW
) -> tuple[list[T], list[T]]:
    """지금 시각 기준으로 (이미 떠난 열차, 앞으로 탈 열차). 둘 다 지금과 가까운 것부터.

    앞으로 탈 열차의 첫 번째가 결과 첫 카드, 이미 떠난 열차는 [이전 열차]로 넘겨 본다.
    """
    past = [r for r in rides if now - past_window <= r.depart < now]
    upcoming = [r for r in rides if now <= r.depart < now + ahead_window]
    past.reverse()
    return past, upcoming


def service_day(now: datetime, holidays: frozenset[date] = frozenset()) -> tuple[str, int]:
    """한국 시각 -> (시간표 요일, 운행일 0시부터 센 초).

    새벽 4시 전이면 전날 운행일로 보고 24시간을 더한다(토요일 00:30 → 금요일 24:30).
    요일은 'weekday'(월~금), 'saturday', 'holiday'(일요일과 holidays에 든 날).
    """
    secs = now.hour * 3600 + now.minute * 60 + now.second
    day = now.date()
    if secs < DAY_START:
        day -= timedelta(days=1)
        secs += 24 * 3600
    if day in holidays or day.weekday() == 6:
        return "holiday", secs
    if day.weekday() == 5:
        return "saturday", secs
    return "weekday", secs


# ---- 03: 경유역과 한 번 갈아타기 ----


@dataclass(frozen=True)
class ViaPoint:
    """경유역을 어디서 어떻게 지나는지. 결과 카드의 “수원역을 8시 55분에 경유해요” 줄."""

    leg: int  # 몇 번째 열차에서(0부터)
    time: int  # 그 역에 닿는 시각. 서지 않고 지나가면 지나가는 시각
    stop: bool  # False면 급행이 서지 않고 지나감(“수원역은 서지 않고 지나가요”)
    transfer: bool  # 그 역에서 갈아타는지(갈아타는 역 카드에 “경유역” 표시)


@dataclass(frozen=True)
class Journey:
    """출발역에서 도착역까지 가는 길 하나: 열차 하나, 또는 같은 호선 안에서 한 번 갈아타기."""

    legs: tuple[Ride, ...]  # 탈 열차 순서대로. 1개면 바로 가는 열차
    transfer_at: str | None = None  # 갈아타는 역 코드
    via: ViaPoint | None = None

    @property
    def depart(self) -> int:
        return self.legs[0].depart

    @property
    def arrive(self) -> int:
        return self.legs[-1].arrive

    @property
    def duration(self) -> int:
        return self.arrive - self.depart


def make_ride(train: dict, i: int, j: int) -> Ride:
    """열차와 탈·내릴 순번으로 Ride를 만든다."""
    s = train["stops"]
    return Ride(train["train_no"], train["direction"], train["express"], train["destination"], s[i]["depart"], s[j]["arrive"], i, j)


def find_station(train: dict, i: int, j: int, code: str) -> int | None:
    """정차 목록 i번부터 j번 사이(양 끝 포함)에 그 역이 있으면 순번. 서지 않고 지나가는 역도 찾는다."""
    for k in range(i, j + 1):
        if train["stops"][k]["station"] == code:
            return k
    return None


def make_journey(parts: list[tuple[dict, int, int]], via_code: str | None) -> Journey:
    """(열차, 탈 순번, 내릴 순번) 목록 -> Journey. 경유역이 어디 있는지도 찾아 둔다."""
    legs = tuple(make_ride(t, i, j) for t, i, j in parts)
    transfer_at = parts[0][0]["stops"][parts[0][2]]["station"] if len(parts) > 1 else None
    via = None
    if via_code is not None:
        for n, (t, i, j) in enumerate(parts):
            k = find_station(t, i, j, via_code)
            if k is None:
                continue
            s = t["stops"][k]
            via = ViaPoint(n, s["arrive"] if s["stop"] else s["depart"], s["stop"], via_code == transfer_at)
            break
    return Journey(legs, transfer_at, via)


def journeys(
    trains: list[dict],
    from_code: str,
    to_code: str,
    via_code: str | None = None,
    start: int = 0,
    end: int = 48 * 3600,
    walk: int = WALK,
) -> list[Journey]:
    """출발역을 start 이상 end 미만에 떠나는 열차마다, 가장 빨리 도착하는 길 하나. 떠나는 시각 순서.

    - 그 열차로 바로 가거나, 가는 길의 어느 역에서 내려 다른 열차로 한 번 갈아탄다.
    - 경유역이 있으면 그 역을 지나는(서지 않아도 됨) 길만.
    - 갈아탈 때는 앞 열차 도착 뒤 walk초가 지나야 다음 열차를 탈 수 있다.
    """
    # 1) 갈아탈 두 번째 열차 후보: 도착역에 서는 열차를, 그 앞에 서는 역마다 모아 둔다
    second: dict[str, list[tuple[dict, int, int]]] = defaultdict(list)
    for u in trains:
        q = stop_index(u, to_code)
        if q is None:
            continue
        b = stop_index(u, from_code)
        if b is not None and b < q:  # 출발역에서 바로 타면 되는 열차는 갈아탈 필요가 없다
            continue
        for p in range(q):
            if u["stops"][p]["stop"]:
                second[u["stops"][p]["station"]].append((u, p, q))

    # 2) 출발역에서 타는 열차마다 가장 빨리 닿는 길
    found = []
    for t in trains:
        i = stop_index(t, from_code)
        if i is None:
            continue
        depart = t["stops"][i]["depart"]
        if depart is None or not start <= depart < end:
            continue

        best = None
        j = stop_index(t, to_code)
        if j is not None and j > i and (via_code is None or find_station(t, i, j, via_code) is not None):
            best = make_journey([(t, i, j)], via_code)

        for m in range(i + 1, len(t["stops"])):
            x = t["stops"][m]
            if x["station"] == to_code:  # 도착역을 지나쳐 갈아타고 되돌아오는 길은 보지 않는다
                break
            if not x["stop"]:
                continue
            if best and x["arrive"] >= best.arrive:  # 여기서 내려도 이미 찾은 길보다 늦다
                break
            for u, p, q in second.get(x["station"], []):
                if u is t:
                    continue
                if u["stops"][p]["depart"] < x["arrive"] + walk:  # 갈아탈 시간이 모자람
                    continue
                if best and u["stops"][q]["arrive"] >= best.arrive:
                    continue
                if via_code is not None and find_station(t, i, m, via_code) is None and find_station(u, p, q, via_code) is None:
                    continue
                best = make_journey([(t, i, m), (u, p, q)], via_code)
        if best:
            found.append(best)
    found.sort(key=lambda r: r.depart)
    return found
