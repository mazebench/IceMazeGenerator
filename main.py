#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from upload_maze import DuplicateMazeError, check_repo_access, upload_maze_with_retry
from worker.run_hillclimb import (
    DEFAULT_BINARY,
    DEFAULT_RESULTS_DIR,
    DEFAULT_SOURCE,
    HEIGHT,
    MAX_CHANGES,
    MAX_THREADS,
    MAX_WALLS,
    MIN_RESULT,
    WIDTH,
    run_hillclimb_series,
)


def should_upload(outcome: dict, min_result: int) -> bool:
    if outcome["save_status"] == "saved":
        return True
    if outcome["save_status"] == "not_saved":
        return outcome["result"]["threes_along_diameter"] >= min_result
    return False


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Run the hill-climb maze generator and upload each qualifying result "
            "to the IceMazeDatabase GitHub repository."
        )
    )
    parser.add_argument("--count", type=int, default=1, help="Number of independent hill-climb runs.")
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
        help="Maximum number of cell toggles in one hill-climb move.",
    )
    parser.add_argument(
        "--max-threads",
        type=int,
        default=MAX_THREADS,
        help="Maximum worker threads for neighborhood evaluation. Use -1 for all available threads.",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
        help="C++ hill-climb optimizer source file.",
    )
    parser.add_argument(
        "--binary",
        type=Path,
        default=DEFAULT_BINARY,
        help="Compiled optimizer binary.",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=DEFAULT_RESULTS_DIR,
        help="Directory for local result files used by the existing dedupe flow.",
    )
    parser.add_argument(
        "--min-result",
        type=int,
        default=MIN_RESULT,
        help="Minimum difficulty required before a result is saved and uploaded.",
    )
    args = parser.parse_args()

    outcomes = run_hillclimb_series(
        count=args.count,
        width=args.width,
        height=args.height,
        wall_prob=args.wall_prob,
        max_walls=args.max_walls,
        max_changes=args.max_changes,
        max_threads=args.max_threads,
        source=args.source,
        binary=args.binary,
        results_dir=args.results_dir,
        min_result=args.min_result,
        emit_progress=True,
    )

    upload_candidates = [outcome for outcome in outcomes if should_upload(outcome, args.min_result)]
    if not upload_candidates:
        print("No qualifying mazes to upload.")
        return

    check_repo_access()

    failures = 0
    for index, outcome in enumerate(upload_candidates, start=1):
        result = outcome["result"]
        print(result)
        result = {
            "seed": result["seed"],
            "width": result["width"],
            "height": result["height"],
            "diameter": result["diameter"],
            "threes_along_diameter": result["threes_along_diameter"],
            "open_cells": result["open_cells"],
            "states": result["states"],
            "start": result["start"],
            "end": result["end"],
            "path": result["path"],
            "annotated_board": result["annotated_board"]
        }

        try:
            game_id, uploaded_path = upload_maze_with_retry(result)
            print(f"Upload {index}/{len(upload_candidates)}: uploaded {uploaded_path} (game_id={game_id})")
        except DuplicateMazeError as exc:
            print(f"Upload {index}/{len(upload_candidates)}: duplicate {exc.path} (game_id={exc.game_id})")
        except Exception as exc:
            failures += 1
            print(f"Upload {index}/{len(upload_candidates)}: failed for seed {result['seed']}: {exc}")

    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
