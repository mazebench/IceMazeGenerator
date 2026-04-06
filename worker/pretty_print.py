from __future__ import annotations

from pathlib import Path
from typing import Any, Optional


def format_positions(positions: Optional[list[list[int]]]) -> str:
    if not positions:
        return "null"
    return "[" + ", ".join(f"({row},{col})" for row, col in positions) + "]"


def print_human_readable(
    index: int,
    total: Optional[int],
    result: dict[str, Any],
    save_status: str,
    saved_path: Optional[Path],
    min_result: int,
) -> None:
    if result["threes_along_diameter"] < min_result:
        return

    if total is None:
        print(f"Run {index}")
    else:
        print(f"Run {index}/{total}")
    print(f"date: {result['date']}")
    print(f"seed: {result['seed']}")
    print(f"players: {result.get('players', 2)}")
    print(f"diameter: {result['diameter']}")
    print(f"open cells: {result['open_cells']}")
    print(f"states: {result['states']}")
    # print(f"max walls: {result.get('max_walls', result.get('max_interior_walls'))}")
    # print(f"accepted toggles: {result['iterations']}")
    # if "max_threads" in result:
        # print(f"max threads: {result['max_threads']}")
    # if "threads_used" in result:
        # print(f"threads used: {result['threads_used']}")
    # print(f"neighborhoods examined: {result['neighborhoods_examined']}")
    print(f"threes: {result['threes_along_diameter']}")

    start = result.get("start")
    end = result.get("end")

    print(f"start: {format_positions(start)}")
    print(f"end:   {format_positions(end)}")

    path = result.get("path", "")
    print(f"shortest path: {path}")
    print("annotated board:")
    print(result.get("annotated_board_text", ""))

    # print(
    #     f"evaluations: {result['evaluations']} "
    #     f"(unique: {result['unique_evaluations']}, cache hits: {result['cache_hits']})"
    # )

    if save_status == "saved":
        print(f"saved to: {saved_path}")
    elif save_status == "dup":
        print(f"not saved: duplicate board in {saved_path}")
    elif save_status == "below_min":
        print(f"not saved: threes ({result['threes_along_diameter']}) < MIN_RESULT ({min_result})")
    else:
        print("not saved")

    print()
