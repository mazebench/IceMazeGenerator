#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    from .relative_neighborhood import (
        DEFAULT_BINARY,
        DEFAULT_SOURCE,
        HEIGHT,
        PLAYERS,
        WIDTH,
        compile_if_needed,
    )
except ImportError:
    from relative_neighborhood import (
        DEFAULT_BINARY,
        DEFAULT_SOURCE,
        HEIGHT,
        PLAYERS,
        WIDTH,
        compile_if_needed,
    )

__all__ = ["bucket_game_ids_by_difficulty"]


def bucket_game_ids_by_difficulty(
    *,
    wall_count: int = 5,
    min_difficulty: int = 15,
    width: int = WIDTH,
    height: int = HEIGHT,
    players: int = PLAYERS,
    source: Path = DEFAULT_SOURCE,
    binary: Path = DEFAULT_BINARY,
    show_progress: bool = False,
) -> dict[int, list[int]]:
    total_cells = width * height
    if width < 1 or height < 1:
        raise ValueError("width and height must be at least 1.")
    if total_cells > 64:
        raise ValueError("Boards larger than 64 cells cannot be encoded into a game_id.")
    if players < 1 or players > total_cells:
        raise ValueError("players must be between 1 and width * height.")
    if wall_count < 0 or wall_count > total_cells:
        raise ValueError("wall_count must be between 0 and width * height.")
    if min_difficulty < 0:
        raise ValueError("min_difficulty must be non-negative.")

    compile_if_needed(source=source, binary=binary)

    cmd = [
        str(binary.resolve()),
        "combo_buckets_json",
        str(width),
        str(height),
        str(wall_count),
        str(min_difficulty),
        str(players),
    ]
    proc = subprocess.run(
        cmd,
        check=True,
        stdout=subprocess.PIPE,
        stderr=None if show_progress else subprocess.PIPE,
        text=True,
    )

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Combination helper returned invalid JSON: {exc}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        ) from exc

    if not isinstance(payload, dict):
        raise RuntimeError("Combination helper returned a non-object JSON payload.")

    buckets: dict[int, list[int]] = {}
    for difficulty_key, game_ids in payload.items():
        difficulty = int(difficulty_key)
        if not isinstance(game_ids, list):
            raise RuntimeError(f"Bucket for difficulty {difficulty} is not a JSON list.")
        buckets[difficulty] = [int(game_id) for game_id in game_ids]

    return dict(sorted(buckets.items(), reverse=True))


def _json_ready(buckets: dict[int, list[int]]) -> dict[str, list[int]]:
    return {str(difficulty): game_ids for difficulty, game_ids in sorted(buckets.items(), reverse=True)}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Enumerate every board with a fixed number of walls, score each board, "
            "and bucket all game_ids whose difficulty meets the threshold."
        )
    )
    parser.add_argument("--width", type=int, default=WIDTH, help="Board width.")
    parser.add_argument("--height", type=int, default=HEIGHT, help="Board height.")
    parser.add_argument("--players", type=int, default=PLAYERS, help="Number of synchronized players.")
    parser.add_argument("--walls", type=int, default=5, help="Exact number of wall cells to place.")
    parser.add_argument(
        "--min-difficulty",
        type=int,
        default=15,
        help="Only include boards whose difficulty is at least this value.",
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="C++ scorer source file.")
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY, help="Compiled scorer binary.")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional JSON output path. If omitted, the bucket dict is printed to stdout.",
    )
    args = parser.parse_args()

    combo_count = math.comb(args.width * args.height, args.walls)
    print(
        f"Scoring {combo_count:,} boards for a {args.width}x{args.height} grid "
        f"with {args.walls} walls and min difficulty {args.min_difficulty}...",
        file=sys.stderr,
        flush=True,
    )

    buckets = bucket_game_ids_by_difficulty(
        wall_count=args.walls,
        min_difficulty=args.min_difficulty,
        width=args.width,
        height=args.height,
        players=args.players,
        source=args.source.resolve(),
        binary=args.binary.resolve(),
        show_progress=True,
    )

    payload = _json_ready(buckets)
    rendered = json.dumps(payload, indent=2) + "\n"
    if args.output is None:
        print(rendered, end="")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered)
        qualifying = sum(len(game_ids) for game_ids in buckets.values())
        print(
            f"Saved {qualifying:,} qualifying boards across {len(buckets)} difficulty buckets to {args.output}",
            file=sys.stderr,
            flush=True,
        )


if __name__ == "__main__":
    main()
