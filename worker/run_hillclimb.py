#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import json
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterator, Optional

try:
    from .pretty_print import print_human_readable
    from .results_storage import append_result_by_generated_diameter
except ImportError:
    from pretty_print import print_human_readable
    from results_storage import append_result_by_generated_diameter

MIN_RESULT = 35
PLAYERS = 1
WIDTH, HEIGHT = 8, 8
MAX_WALLS = -1
SERIES = 1_000_000
MAX_CHANGES = 2
MAX_THREADS = 6
WORKER_DIR = Path(__file__).resolve().parent
REPO_ROOT = WORKER_DIR.parent
DEFAULT_SOURCE = WORKER_DIR / "hillclimb.cpp"
DEFAULT_BINARY = WORKER_DIR / "hillclimb"
DEFAULT_RESULTS_DIR = REPO_ROOT / "results"

SAVE_LOCALLY = False

def add_difficulty_metrics(result: dict[str, Any]) -> dict[str, Any]:
    options_along_diameter = result.get("options_along_diameter")
    if isinstance(options_along_diameter, list):
        result["threes_along_diameter"] = sum(1 for x in options_along_diameter if x >= 3)
        return result

    if "three_plus_options_within_diameter" in result:
        result["threes_along_diameter"] = int(result["three_plus_options_within_diameter"])
        return result

    raise SystemExit("Optimizer result does not contain a difficulty metric.")


def compile_if_needed(source: Path, binary: Path) -> None:
    dependencies = [source]
    solver_impl = source.with_name("ice_maze_solver.cpp")
    if solver_impl.exists():
        dependencies.append(solver_impl)
    latest_dependency_mtime = max(path.stat().st_mtime for path in dependencies)

    if binary.exists() and binary.stat().st_mtime >= latest_dependency_mtime:
        return

    cmd = [
        "g++",
        "-O3",
        "-march=native",
        "-std=c++20",
        str(source),
        "-o",
        str(binary),
    ]
    print("Compiling:", " ".join(cmd))
    subprocess.run(cmd, check=True)


def generate_new_seed() -> int:
    return secrets.randbits(64)


def run_one(
    binary: Path,
    width: int,
    height: int,
    players: int,
    wall_prob: float,
    seed: int,
    max_walls: int,
    max_changes: int,
    max_threads: int,
) -> dict[str, Any]:
    cmd = [
        str(binary.resolve()),
        "run_json",
        str(width),
        str(height),
        f"{wall_prob:.12g}",
        str(seed),
        str(max_walls),
        str(max_changes),
        str(max_threads),
        str(players),
    ]

    proc = subprocess.run(cmd, check=True, capture_output=True, text=True)

    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        raise SystemExit(f"Optimizer returned invalid JSON: {e}")

    result["date"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    result["width"] = width
    result["height"] = height
    result["players"] = players
    result["max_walls"] = max_walls
    result["max_changes"] = max_changes
    result["max_threads"] = max_threads
    result["seed"] = seed
    return add_difficulty_metrics(result)


def _normalize_board_lines(board_lines: list[str]) -> list[str]:
    if not board_lines:
        raise SystemExit("Board must contain at least one row.")

    width = len(board_lines[0])
    if width == 0:
        raise SystemExit("Board rows must be non-empty.")

    normalized: list[str] = []
    for row in board_lines:
        if len(row) != width:
            raise SystemExit("Board rows do not all have the same length.")
        normalized.append("".join("#" if ch == "#" else "." for ch in row))

    return normalized


def run_one_from_board(
    binary: Path,
    board_lines: list[str],
    players: int,
    max_walls: int,
    max_changes: int,
    max_threads: int,
) -> dict[str, Any]:
    normalized_board = _normalize_board_lines(board_lines)
    cmd = [
        str(binary.resolve()),
        "run_board_json",
        str(max_changes),
        str(max_threads),
        str(players),
        str(max_walls),
    ]

    proc = subprocess.run(
        cmd,
        check=True,
        capture_output=True,
        text=True,
        input="\n".join(normalized_board),
    )

    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        raise SystemExit(f"Optimizer returned invalid JSON: {e}")

    result["date"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    result["width"] = len(normalized_board[0])
    result["height"] = len(normalized_board)
    result["players"] = players
    result["max_walls"] = max_walls
    result["max_changes"] = max_changes
    result["max_threads"] = max_threads
    result["seed"] = 0
    return add_difficulty_metrics(result)


def run_hillclimb_series(
    count: Optional[int] = SERIES,
    players: int = PLAYERS,
    width: int = WIDTH,
    height: int = HEIGHT,
    wall_prob: float = 0.05,
    max_walls: int = MAX_WALLS,
    max_changes: int = MAX_CHANGES,
    max_threads: int = MAX_THREADS,
    source: Path = DEFAULT_SOURCE,
    binary: Path = DEFAULT_BINARY,
    results_dir: Optional[Path] = DEFAULT_RESULTS_DIR,
    min_result: int = MIN_RESULT,
    emit_progress: bool = True,
) -> list[dict[str, Any]]:
    return list(
        iter_hillclimb_runs(
            count=count,
            players=players,
            width=width,
            height=height,
            wall_prob=wall_prob,
            max_walls=max_walls,
            max_changes=max_changes,
            max_threads=max_threads,
            source=source,
            binary=binary,
            results_dir=results_dir,
            min_result=min_result,
            emit_progress=emit_progress,
        )
    )


def iter_hillclimb_runs(
    count: Optional[int],
    players: int = PLAYERS,
    width: int = WIDTH,
    height: int = HEIGHT,
    wall_prob: float = 0.05,
    max_walls: int = MAX_WALLS,
    max_changes: int = MAX_CHANGES,
    max_threads: int = MAX_THREADS,
    source: Path = DEFAULT_SOURCE,
    binary: Path = DEFAULT_BINARY,
    results_dir: Optional[Path] = DEFAULT_RESULTS_DIR,
    min_result: int = MIN_RESULT,
    emit_progress: bool = True,
) -> Iterator[dict[str, Any]]:
    source = source.resolve()
    binary = binary.resolve()
    resolved_results_dir = results_dir.resolve() if results_dir is not None else None

    compile_if_needed(source, binary)

    run_index = 0
    while count is None or run_index < count:
        run_index += 1
        seed = generate_new_seed()

        result = run_one(
            binary,
            width,
            height,
            players,
            wall_prob,
            seed,
            max_walls,
            max_changes,
            max_threads,
        )

        save_status = "not_saved"
        saved_path: Optional[Path] = None
        if resolved_results_dir is not None:
            if SAVE_LOCALLY:
                save_status, saved_path = append_result_by_generated_diameter(
                    result=result,
                    results_dir=resolved_results_dir,
                    players=players,
                    width=width,
                    height=height,
                    min_result=min_result,
                )
        elif result["threes_along_diameter"] < min_result:
            save_status = "below_min"

        if emit_progress:
            print_human_readable(
                index=run_index,
                total=count,
                result=result,
                save_status=save_status,
                saved_path=saved_path,
                min_result=min_result,
            )

        yield {
            "result": result,
            "save_status": save_status,
            "saved_path": saved_path,
        }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Run the ice-maze hill-climb multiple times and append each result into "
            "/results/*.json. Each run starts from one random board, climbs until no "
            "move with up to N cell toggles improves it, and stops. Board edges act "
            "as implicit walls, so no padded border is added."
        )
    )
    parser.add_argument(
        "--count",
        type=int,
        default=None,
        help="Total number of independent hill-climb runs. Omit to run until interrupted.",
    )
    parser.add_argument("--players", type=int, default=PLAYERS, help="Number of synchronized players in the maze.")
    parser.add_argument("--width", type=int, default=WIDTH, help="Playable board width.")
    parser.add_argument("--height", type=int, default=HEIGHT, help="Playable board height.")
    parser.add_argument("--wall-prob", type=float, default=0.05, help="Initial wall probability.")
    parser.add_argument(
        "--max-walls",
        "--max-interior-walls",
        dest="max_walls",
        type=int,
        default=MAX_WALLS,
        help="Maximum allowed number of wall cells. Use -1 for no cap.",
    )
    parser.add_argument(
        "--max-changes",
        type=int,
        default=MAX_CHANGES,
        help="Maximum number of cell toggles in one hill-climb move (searches all moves with 1..N changes).",
    )
    parser.add_argument(
        "--max-threads",
        type=int,
        default=MAX_THREADS,
        help="Maximum worker threads for neighborhood evaluation. Use -1 for all available threads.",
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="C++ hill-climb optimizer source file.")
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY, help="Compiled optimizer binary.")
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR, help="Directory containing results files.")
    args = parser.parse_args()

    if args.count is not None and args.count < 1:
        raise SystemExit("--count must be at least 1.")
    if args.players < 1:
        raise SystemExit("--players must be at least 1.")

    try:
        for _ in iter_hillclimb_runs(
            count=args.count,
            players=args.players,
            width=args.width,
            height=args.height,
            wall_prob=args.wall_prob,
            max_walls=args.max_walls,
            max_changes=args.max_changes,
            max_threads=args.max_threads,
            source=args.source,
            binary=args.binary,
            results_dir=args.results_dir,
            min_result=MIN_RESULT,
            emit_progress=True,
        ):
            pass
    except KeyboardInterrupt:
        print("\nStopped hill-climb loop.")


if __name__ == "__main__":
    main()
