"""실시간 위치 API 녹화 스크립트.

정해 둔 시간대에 위치 API를 일정 간격으로 불러 원본 응답을 그대로 파일에 쌓는다.
녹화는 지연 계산 설계 확인(갱신 간격, 도착 기록 누락, 매칭률)과 재생 테스트에 쓴다.
제품 수집기와는 별개다.

    uv run python scripts/record_positions.py                      # 기본 시간대, 1호선, 평일 하루
    caffeinate -i uv run python scripts/record_positions.py --days 3   # 평일 3일 이어서 (Mac 잠자기 방지)
    uv run python scripts/record_positions.py --windows 06:30-09:30 --interval 20
    uv run python scripts/record_positions.py --now 2              # 지금부터 2분만 (시험용)

저장: backend/data/recordings/<호선>/<날짜>.jsonl.gz (git 제외)
  한 줄 = {"fetched_at": 부른 시각(KST), "elapsed_ms": 응답 시간, "status": HTTP 상태, "body": 원본 응답}
  줄마다 따로 압축해 이어 붙이므로, 중간에 꺼져도 그때까지 쌓인 줄은 남는다.
  읽기: gzip.open(path, "rt") 로 한 줄씩 json.loads

하루 한도: 실시간 키는 하루 1,000회. 이 스크립트가 그날 부른 횟수를
backend/data/recordings/usage/<날짜>.txt 에 세고, --daily-cap 에 닿으면 멈춘다.
(다른 프로그램이 같은 키로 부른 횟수는 세지 못하므로 여유를 둔다.)
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import signal
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from app.config import settings

KST = ZoneInfo("Asia/Seoul")
REALTIME_BASE = "http://swopenAPI.seoul.go.kr/api/subway"
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "recordings"
# 06:30~09:30(540회) + 17:30~19:45(405회) = 945회. 하루 1,000회 안에 여유를 남긴다.
DEFAULT_WINDOWS = "06:30-09:30,17:30-19:45"

stop = asyncio.Event()


def now() -> datetime:
    return datetime.now(KST)


def parse_windows(text: str, day: date) -> list[tuple[datetime, datetime]]:
    """'06:30-09:30,17:30-19:45' -> 그날의 (시작, 끝) 목록."""
    out = []
    for part in text.split(","):
        a, b = part.strip().split("-")
        start = datetime.combine(day, datetime.strptime(a, "%H:%M").time(), KST)
        end = datetime.combine(day, datetime.strptime(b, "%H:%M").time(), KST)
        if end <= start:
            raise SystemExit(f"시간대가 이상합니다: {part}")
        out.append((start, end))
    return sorted(out)


class Usage:
    """그날 이 스크립트가 부른 횟수 (파일에 저장해 재실행해도 이어서 센다)."""

    def __init__(self, day: date) -> None:
        self.path = DATA_DIR / "usage" / f"{day:%Y-%m-%d}.txt"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.count = int(self.path.read_text()) if self.path.exists() else 0

    def add(self) -> None:
        self.count += 1
        self.path.write_text(str(self.count))


def append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "at", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


async def fetch(client: httpx.AsyncClient, line: str) -> dict:
    url = f"{REALTIME_BASE}/{settings.seoul_realtime_api_key}/json/realtimePosition/0/999/{line}"
    fetched_at = now()
    t0 = time.monotonic()
    try:
        r = await client.get(url)
        status = r.status_code
        try:
            body: object = r.json()
        except ValueError:
            body = r.text
    except httpx.HTTPError as e:
        status, body = None, f"{type(e).__name__}: {e}"
    return {
        "fetched_at": fetched_at.isoformat(timespec="milliseconds"),
        "elapsed_ms": round((time.monotonic() - t0) * 1000),
        "status": status,
        "body": body,
    }


def describe(record: dict) -> str:
    body = record["body"]
    if isinstance(body, dict):
        err = body.get("errorMessage") or {}
        trains = len(body.get("realtimePositionList") or [])
        return f"{err.get('code')} 열차 {trains}대"
    return f"HTTP {record['status']} {str(body)[:80]}"


async def sleep_until(t: datetime) -> None:
    while not stop.is_set() and (left := (t - now()).total_seconds()) > 0:
        try:
            await asyncio.wait_for(stop.wait(), timeout=min(left, 60))
        except TimeoutError:
            pass


async def record_window(client: httpx.AsyncClient, args: argparse.Namespace, start: datetime, end: datetime, usage: Usage) -> int:
    """한 시간대를 녹화한다. 간격은 '부른 뒤 쉬기'가 아니라 시작 시각 기준 고정 박자."""
    path = DATA_DIR / args.line / f"{start:%Y-%m-%d}.jsonl.gz"
    print(f"[{now():%H:%M:%S}] 녹화 시작 {start:%H:%M}~{end:%H:%M}, {args.interval}초 간격 → {path}")
    calls, failures = 0, 0
    tick = time.monotonic()
    while not stop.is_set() and now() < end:
        if usage.count >= args.daily_cap:
            print(f"[{now():%H:%M:%S}] 그날 {usage.count}회 불러 상한({args.daily_cap})에 닿아 이 시간대 녹화를 멈춤")
            break
        record = await fetch(client, args.line)
        usage.add()
        append(path, record)
        calls += 1
        code = record["body"].get("errorMessage", {}).get("code") if isinstance(record["body"], dict) else None
        failures = 0 if code == "INFO-000" else failures + 1
        if calls == 1 or calls % 30 == 0 or failures:
            print(f"[{now():%H:%M:%S}] {calls}회째 (그날 {usage.count}회) {describe(record)} {record['elapsed_ms']}ms")
        if failures >= 5:
            print(f"[{now():%H:%M:%S}] 5회 연속 실패해 멈춤. 마지막 응답: {describe(record)}")
            stop.set()
            break
        tick += args.interval
        wait = tick - time.monotonic()
        if wait < 0:  # 응답이 간격보다 오래 걸렸으면 박자를 다시 맞춘다
            tick = time.monotonic()
            continue
        try:
            await asyncio.wait_for(stop.wait(), timeout=wait)
        except TimeoutError:
            pass
    print(f"[{now():%H:%M:%S}] 녹화 끝: {calls}회, 파일 {path.stat().st_size / 1024:.0f}KB" if path.exists() else "녹화 없음")
    return calls


async def main() -> None:
    ap = argparse.ArgumentParser(description="실시간 위치 API 녹화")
    ap.add_argument("--line", default="1호선", help="위치 API 호선 이름 (예: 1호선, 4호선)")
    ap.add_argument("--windows", default=DEFAULT_WINDOWS, help=f"녹화 시간대, 쉼표로 여러 개 (기본 {DEFAULT_WINDOWS})")
    ap.add_argument("--interval", type=int, default=20, help="호출 간격(초), 기본 20")
    ap.add_argument("--daily-cap", type=int, default=960, help="이 스크립트가 하루에 부를 최대 횟수, 기본 960")
    ap.add_argument("--days", type=int, default=1, help="녹화할 날 수, 기본 1. 오늘 남은 시간대가 없으면 다음 날부터 센다")
    ap.add_argument("--weekends", action="store_true", help="토·일도 녹화 (기본은 평일만)")
    ap.add_argument("--now", type=float, metavar="분", help="시간대 대신 지금부터 n분만 녹화 (시험용)")
    args = ap.parse_args()
    if not settings.seoul_realtime_api_key:
        raise SystemExit("backend/.env 에 SEOUL_REALTIME_API_KEY 를 넣어 주세요.")
    if args.interval < 10:
        raise SystemExit("간격은 10초 이상으로 해 주세요.")

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    async with httpx.AsyncClient(timeout=15) as client:
        if args.now:
            usage = Usage(now().date())
            start = now()
            total = await record_window(client, args, start, start + timedelta(minutes=args.now), usage)
            print(f"끝: 이번 실행 {total}회, 오늘 누적 {usage.count}회")
            return

        day, done, total = now().date(), 0, 0
        while done < args.days and not stop.is_set():
            windows = [(s, e) for s, e in parse_windows(args.windows, day) if e > now()]
            if not windows or (day.weekday() >= 5 and not args.weekends):
                day += timedelta(days=1)
                continue
            usage = Usage(day)
            planned = sum(int((e - max(s, now())).total_seconds() // args.interval) + 1 for s, e in windows)
            print(f"{day:%m/%d}({'월화수목금토일'[day.weekday()]}) {args.line} 녹화 예정: " + ", ".join(f"{s:%H:%M}~{e:%H:%M}" for s, e in windows)
                  + f" (약 {planned}회, 그날 이미 {usage.count}회, 상한 {args.daily_cap}회) [{done + 1}/{args.days}일째]")
            for start, end in windows:
                if stop.is_set():
                    break
                if now() < start:
                    print(f"[{now():%m/%d %H:%M:%S}] {start:%m/%d %H:%M}까지 대기")
                    await sleep_until(start)
                if not stop.is_set():
                    total += await record_window(client, args, max(start, now()), end, usage)
            done += 1
            day += timedelta(days=1)
    print(f"끝: 이번 실행 {total}회")


if __name__ == "__main__":
    asyncio.run(main())
