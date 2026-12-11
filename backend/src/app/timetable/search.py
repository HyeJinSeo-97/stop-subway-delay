"""탈 열차 찾기 (I/O 없는 계산).

입력: 시간표 파일의 하루치 열차 목록(build.py가 만든 것), 출발역·도착역 코드, 지금 시각(초).
출력: 바로 가는 열차(Ride) 목록. 결과 화면 캐러셀의 '지금 탈 열차'와 앞뒤 열차가 된다.

경유역과 같은 호선 안에서 갈아타기(일반 → 급행)는 03에서 더한다.
지연은 아직 넣지 않는다(시간표 그대로, 07에서 더함).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

DAY_START = 4 * 3600  # 운행일 경계: 새벽 4시 전은 전날 운행일(막차가 25시대까지 있음)
PAST_WINDOW = 3600  # 이미 떠난 열차는 지난 1시간 안의 것만
AHEAD_WINDOW = 3 * 3600  # 앞으로 3시간 안에 떠나는 열차까지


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


def drop_overtaken(rides: list[Ride]) -> list[Ride]:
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


def around(
    rides: list[Ride], now: int, past_window: int = PAST_WINDOW, ahead_window: int = AHEAD_WINDOW
) -> tuple[list[Ride], list[Ride]]:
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
