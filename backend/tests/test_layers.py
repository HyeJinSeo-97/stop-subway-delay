"""모듈 import 방향 검사.

app 아래 모듈은 자기보다 아래 층만 import할 수 있다 (FSD의 층 규칙과 같은 생각).
같은 층끼리도 import하지 않는다. main.py는 예외로 모든 모듈을 연결한다.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "src" / "app"

# 숫자가 작을수록 아래 층
LAYERS = {
    "config": 0,
    "core": 0,
    "sources": 1,
    "lines": 2,
    "timetable": 3,
    "delay": 4,
    "collector": 5,
    "live": 6,
    "stations": 7,
    "issues": 7,
}


def imported_modules(path: Path) -> set[str]:
    """파일이 import하는 app 아래 최상위 모듈 이름들."""
    tree = ast.parse(path.read_text())
    pkg = path.relative_to(APP).parts[:-1]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # 상대 import: 현재 패키지 기준으로 풀어 쓴다
                base = list(pkg[: len(pkg) - node.level + 1])
                mod = ".".join(["app", *base, *([node.module] if node.module else [])])
                names = [mod] if node.module or base else [f"app.{a.name}" for a in node.names]
            else:
                names = [node.module or ""]
        else:
            continue
        for name in names:
            parts = name.split(".")
            if parts[0] == "app" and len(parts) > 1:
                found.add(parts[1])
    return found


def test_every_module_has_a_layer() -> None:
    modules = {p.stem if p.is_file() else p.name for p in APP.iterdir() if p.suffix == ".py" or (p / "__init__.py").exists()}
    modules -= {"__init__", "main"}
    assert modules <= LAYERS.keys(), f"층이 정해지지 않은 모듈: {modules - LAYERS.keys()}"


def test_imports_point_down() -> None:
    errors = []
    for path in APP.rglob("*.py"):
        own = path.relative_to(APP).parts[0].removesuffix(".py")
        if own in {"main", "__init__"}:
            continue
        for target in imported_modules(path) - {own}:
            if target in LAYERS and LAYERS[target] >= LAYERS[own]:
                errors.append(f"{path.relative_to(APP)}: {own}(층 {LAYERS[own]}) -> {target}(층 {LAYERS[target]})")
    assert not errors, "아래 층만 import할 수 있습니다:\n" + "\n".join(errors)
