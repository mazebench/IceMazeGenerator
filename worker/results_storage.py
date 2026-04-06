from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

try:
    from .board_symmetry import board_already_exists
except ImportError:
    from board_symmetry import board_already_exists


def load_results(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise SystemExit(f"Could not parse {path}: {e}")
    if not isinstance(data, list):
        raise SystemExit(f"{path} must contain a JSON list.")
    return data


def atomic_write_json(path: Path, data: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def results_path_for(base_dir: Path, players: int, width: int, height: int, threes: int, walls: int) -> Path:
    return base_dir / f"player_{players}" / f"{width}_{height}" / f"walls_{walls}" / f"difficulty_{threes}.json"


def append_result_by_generated_diameter(
    result: dict[str, Any],
    results_dir: Path,
    players: int,
    width: int,
    height: int,
    min_result: int,
) -> tuple[str, Optional[Path]]:
    if "diameter" not in result:
        raise SystemExit("Optimizer result does not contain 'diameter'.")

    try:
        int(result["diameter"])
    except (TypeError, ValueError):
        raise SystemExit(f"Optimizer returned non-integer diameter: {result['diameter']!r}")

    options_along_diameter = result.get("options_along_diameter")
    if not isinstance(options_along_diameter, list):
        raise SystemExit("Optimizer result does not contain a valid 'options_along_diameter' list.")

    result["threes_along_diameter"] = sum(1 for x in options_along_diameter if x >= 3)
    del result["options_along_diameter"]

    result = {
        "players": result.get("players", players),
        "width": result["width"],
        "height": result["height"],
        "diameter": result["diameter"],
        "threes_along_diameter": result["threes_along_diameter"],
        "open_cells": result["open_cells"],
        "states": result["states"],
        "start": result["start"],
        "end": result["end"],
        "path": result["path"],
        "annotated_board": result["annotated_board"],
        "date": result["date"],
    }

    if result["threes_along_diameter"] < min_result:
        print("below min", result["threes_along_diameter"])
        return ("below_min", None)

    walls = result["width"] * result["height"] - result["open_cells"]
    path = results_path_for(results_dir, players, width, height, result["threes_along_diameter"], walls)
    results = load_results(path)

    if board_already_exists(result, results):
        print("DUP")
        return ("dup", path)

    results.append(result)
    atomic_write_json(path, results)
    return ("saved", path)
