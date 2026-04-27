#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import math
import random
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_RESULTS_DIR = REPO_ROOT / "local_hillclimb_results"
DEFAULT_COUNT = 50
DEFAULT_PLAYERS = 1
DEFAULT_WIDTH = 14
DEFAULT_HEIGHT = 14
DEFAULT_WALL_PROBABILITY = 0.10
DEFAULT_MAX_WALLS = -1
DEFAULT_MAX_CHANGES = 1

DIRS = (
    (-1, 0, "U"),
    (1, 0, "D"),
    (0, -1, "L"),
    (0, 1, "R"),
)


@dataclass(frozen=True)
class SearchTrace:
    ok: bool
    diameter: int
    start_state: int
    end_state: int
    edge_endpoint_count: int
    move_dirs: tuple[int, ...]
    options_along_diameter: tuple[int, ...]
    three_plus_options_within_diameter: int
    four_options_within_diameter: int


@dataclass(frozen=True)
class ScoreSummary:
    ok: bool
    diameter: int
    open_cells: int
    states: int
    edge_endpoint_count: int
    three_plus_options_within_diameter: int
    four_options_within_diameter: int


def bit_for(index: int) -> int:
    return 1 << index


def popcount(value: int) -> int:
    bit_count = getattr(value, "bit_count", None)
    if bit_count is not None:
        return bit_count()
    return bin(value).count("1")


def is_wall(wall_bits: int, index: int) -> bool:
    return (wall_bits & bit_for(index)) != 0


def is_edge_cell(row: int, col: int, width: int, height: int) -> bool:
    return row == 0 or row == height - 1 or col == 0 or col == width - 1


def wall_bits_to_rows(width: int, height: int, wall_bits: int) -> list[str]:
    rows: list[str] = []
    for row in range(height):
        chars = []
        for col in range(width):
            index = row * width + col
            chars.append("#" if is_wall(wall_bits, index) else ".")
        rows.append("".join(chars))
    return rows


def random_wall_bits(
    width: int,
    height: int,
    wall_probability: float,
    max_walls: int,
    rng: random.Random,
) -> int:
    total_cells = width * height
    if max_walls < 0:
        wall_bits = 0
        for index in range(total_cells):
            if rng.random() < wall_probability:
                wall_bits |= bit_for(index)
        return wall_bits

    indexes = list(range(total_cells))
    rng.shuffle(indexes)
    desired_walls = sum(1 for _ in range(total_cells) if rng.random() < wall_probability)
    desired_walls = min(desired_walls, max_walls)

    wall_bits = 0
    for index in indexes[:desired_walls]:
        wall_bits |= bit_for(index)
    return wall_bits


def build_transitions(
    width: int,
    height: int,
    wall_bits: int,
) -> tuple[list[tuple[int, int, int, int]], list[tuple[int, int]]]:
    total_cells = width * height
    id_at = [-1] * total_cells
    cells: list[tuple[int, int]] = []

    for index in range(total_cells):
        if not is_wall(wall_bits, index):
            id_at[index] = len(cells)
            cells.append(divmod(index, width))

    transitions: list[tuple[int, int, int, int]] = []
    for row, col in cells:
        moves: list[int] = []
        for d_row, d_col, _ in DIRS:
            next_row = row
            next_col = col
            while True:
                test_row = next_row + d_row
                test_col = next_col + d_col
                if test_row < 0 or test_row >= height or test_col < 0 or test_col >= width:
                    break
                test_index = test_row * width + test_col
                if is_wall(wall_bits, test_index):
                    break
                next_row = test_row
                next_col = test_col
            moves.append(id_at[next_row * width + next_col])
        transitions.append(tuple(moves))  # type: ignore[arg-type]

    return transitions, cells


def compute_search_trace(
    transitions: list[tuple[int, int, int, int]],
    edge_scores: Optional[list[int]] = None,
) -> SearchTrace:
    state_count = len(transitions)
    if state_count == 0:
        return SearchTrace(False, -1, -1, -1, 0, (), (), 0, 0)

    best_distance = -1
    best_start = 0
    best_end = 0
    best_edge_endpoint_count = -1
    seen = [0] * state_count
    dist = [0] * state_count
    queue = [0] * state_count
    generation = 1

    for source in range(state_count):
        head = 0
        tail = 0
        seen[source] = generation
        dist[source] = 0
        queue[tail] = source
        tail += 1

        while head < tail:
            current = queue[head]
            head += 1
            current_dist = dist[current]
            edge_endpoint_count = 0
            if edge_scores is not None:
                edge_endpoint_count = edge_scores[source] + edge_scores[current]
            if current_dist > best_distance or (
                current_dist == best_distance and edge_endpoint_count > best_edge_endpoint_count
            ):
                best_distance = current_dist
                best_start = source
                best_end = current
                best_edge_endpoint_count = edge_endpoint_count

            for next_state in transitions[current]:
                if seen[next_state] != generation:
                    seen[next_state] = generation
                    dist[next_state] = current_dist + 1
                    queue[tail] = next_state
                    tail += 1

        generation += 1

    parent = [-1] * state_count
    parent_move = [-1] * state_count
    dist = [-1] * state_count
    head = 0
    tail = 0
    dist[best_start] = 0
    queue[tail] = best_start
    tail += 1

    while head < tail:
        current = queue[head]
        head += 1
        if current == best_end:
            break
        for move_index, next_state in enumerate(transitions[current]):
            if dist[next_state] == -1:
                dist[next_state] = dist[current] + 1
                parent[next_state] = current
                parent_move[next_state] = move_index
                queue[tail] = next_state
                tail += 1

    reversed_moves: list[int] = []
    current = best_end
    while current != best_start:
        move_index = parent_move[current]
        if move_index < 0:
            raise RuntimeError("Internal solver error: missing parent path.")
        reversed_moves.append(move_index)
        current = parent[current]
    reversed_moves.reverse()

    options: list[int] = []
    three_plus = 0
    four = 0
    current = best_start
    for move_index in reversed_moves:
        valid_nontrivial = sum(1 for next_state in transitions[current] if next_state != current)
        options.append(valid_nontrivial)
        if valid_nontrivial >= 3:
            three_plus += 1
        if valid_nontrivial == 4:
            four += 1
        current = transitions[current][move_index]

    return SearchTrace(
        True,
        best_distance,
        best_start,
        best_end,
        max(best_edge_endpoint_count, 0),
        tuple(reversed_moves),
        tuple(options),
        three_plus,
        four,
    )


def score_wall_bits(width: int, height: int, wall_bits: int) -> ScoreSummary:
    transitions, cells = build_transitions(width, height, wall_bits)
    edge_scores = [1 if is_edge_cell(row, col, width, height) else 0 for row, col in cells]
    trace = compute_search_trace(transitions, edge_scores)
    open_cells = len(transitions)
    return ScoreSummary(
        trace.ok,
        trace.diameter,
        open_cells,
        open_cells,
        trace.edge_endpoint_count,
        trace.three_plus_options_within_diameter,
        trace.four_options_within_diameter,
    )


def render_annotated_board(
    rows: list[str],
    start: Optional[tuple[int, int]],
    end: Optional[tuple[int, int]],
) -> list[str]:
    rendered = [list(row) for row in rows]
    if end is not None:
        end_row, end_col = end
        rendered[end_row][end_col] = "e"
    if start is not None:
        start_row, start_col = start
        rendered[start_row][start_col] = "b" if rendered[start_row][start_col] == "e" else "a"
    return ["".join(row) for row in rendered]


def solve_wall_bits(width: int, height: int, wall_bits: int) -> dict[str, object]:
    transitions, cells = build_transitions(width, height, wall_bits)
    edge_scores = [1 if is_edge_cell(row, col, width, height) else 0 for row, col in cells]
    trace = compute_search_trace(transitions, edge_scores)
    rows = wall_bits_to_rows(width, height, wall_bits)

    if not trace.ok:
        annotated_board = rows
        return {
            "three_plus_options_within_diameter": 0,
            "four_options_within_diameter": 0,
            "options_along_diameter": [],
            "threes_along_diameter": 0,
            "diameter": None,
            "open_cells": 0,
            "states": 0,
            "walls": popcount(wall_bits),
            "start": None,
            "end": None,
            "start_on_edge": False,
            "end_on_edge": False,
            "edge_endpoint_count": 0,
            "edge_endpoints": False,
            "path": "",
            "annotated_board": annotated_board,
            "annotated_board_text": "\n".join(annotated_board),
        }

    start = cells[trace.start_state]
    end = cells[trace.end_state]
    start_on_edge = is_edge_cell(start[0], start[1], width, height)
    end_on_edge = is_edge_cell(end[0], end[1], width, height)
    edge_endpoint_count = int(start_on_edge) + int(end_on_edge)
    path = "".join(DIRS[move_index][2] for move_index in trace.move_dirs)
    annotated_board = render_annotated_board(rows, start, end)
    return {
        "three_plus_options_within_diameter": trace.three_plus_options_within_diameter,
        "four_options_within_diameter": trace.four_options_within_diameter,
        "options_along_diameter": list(trace.options_along_diameter),
        "threes_along_diameter": trace.three_plus_options_within_diameter,
        "diameter": trace.diameter,
        "open_cells": len(cells),
        "states": len(cells),
        "walls": popcount(wall_bits),
        "start": [[start[0], start[1]]],
        "end": [[end[0], end[1]]],
        "start_on_edge": start_on_edge,
        "end_on_edge": end_on_edge,
        "edge_endpoint_count": edge_endpoint_count,
        "edge_endpoints": edge_endpoint_count == 2,
        "path": path,
        "annotated_board": annotated_board,
        "annotated_board_text": "\n".join(annotated_board),
    }


def is_better(candidate: ScoreSummary, current: ScoreSummary) -> bool:
    candidate_key = (
        candidate.three_plus_options_within_diameter,
        candidate.four_options_within_diameter,
        candidate.diameter,
        candidate.edge_endpoint_count,
        candidate.states,
        candidate.open_cells,
    )
    current_key = (
        current.three_plus_options_within_diameter,
        current.four_options_within_diameter,
        current.diameter,
        current.edge_endpoint_count,
        current.states,
        current.open_cells,
    )
    return candidate_key > current_key


def iter_toggle_candidates(total_cells: int, max_changes: int):
    for changes in range(1, max_changes + 1):
        for combo in itertools.combinations(range(total_cells), changes):
            mask = 0
            for index in combo:
                mask |= bit_for(index)
            yield mask, changes


def count_toggle_candidates(total_cells: int, max_changes: int) -> int:
    return sum(math.comb(total_cells, changes) for changes in range(1, max_changes + 1))


def run_single_hill_climb(
    width: int,
    height: int,
    wall_probability: float,
    seed: int,
    max_walls: int,
    max_changes: int,
    max_iterations: Optional[int],
) -> dict[str, object]:
    rng = random.Random(seed)
    wall_bits = random_wall_bits(width, height, wall_probability, max_walls, rng)
    current_wall_count = popcount(wall_bits)
    total_cells = width * height

    cache: dict[int, ScoreSummary] = {}
    total_evaluations = 0
    unique_evaluations = 0
    cache_hits = 0

    def get_eval(candidate_wall_bits: int) -> ScoreSummary:
        nonlocal total_evaluations, unique_evaluations, cache_hits
        total_evaluations += 1
        cached = cache.get(candidate_wall_bits)
        if cached is not None:
            cache_hits += 1
            return cached

        result = score_wall_bits(width, height, candidate_wall_bits)
        cache[candidate_wall_bits] = result
        unique_evaluations += 1
        return result

    current_eval = get_eval(wall_bits)
    iterations = 0
    neighborhoods_examined = 0

    while max_iterations is None or iterations < max_iterations:
        neighborhoods_examined += 1
        best_wall_bits: Optional[int] = None
        best_wall_count = current_wall_count
        best_eval: Optional[ScoreSummary] = None

        for mask, changes in iter_toggle_candidates(total_cells, max_changes):
            removed_walls = popcount(wall_bits & mask)
            candidate_wall_count = current_wall_count + changes - 2 * removed_walls
            if max_walls >= 0 and candidate_wall_count > max_walls:
                continue

            candidate_wall_bits = wall_bits ^ mask
            candidate_eval = get_eval(candidate_wall_bits)
            if not is_better(candidate_eval, current_eval):
                continue

            if best_eval is None or is_better(candidate_eval, best_eval):
                best_wall_bits = candidate_wall_bits
                best_wall_count = candidate_wall_count
                best_eval = candidate_eval

        if best_wall_bits is None or best_eval is None:
            break

        wall_bits = best_wall_bits
        current_wall_count = best_wall_count
        current_eval = best_eval
        iterations += 1

    result = solve_wall_bits(width, height, wall_bits)
    result.update(
        {
            "seed": seed,
            "width": width,
            "height": height,
            "players": 1,
            "wall_probability": wall_probability,
            "max_walls": max_walls,
            "max_changes": max_changes,
            "max_iterations": max_iterations,
            "evaluations": total_evaluations,
            "unique_evaluations": unique_evaluations,
            "cache_hits": cache_hits,
            "iterations": iterations,
            "neighborhoods_examined": neighborhoods_examined,
            "date": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "local_only": True,
            "runner": Path(__file__).name,
        }
    )
    return result


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(data, indent=2) + "\n")
    temp_path.replace(path)


def make_batch_dir(results_dir: Path, players: int, width: int, height: int, batch_name: Optional[str]) -> Path:
    base_dir = results_dir / f"player_{players}" / f"{width}_{height}"
    name = batch_name or dt.datetime.now().strftime("batch_%Y%m%d_%H%M%S")
    batch_dir = base_dir / name
    if batch_dir.exists():
        raise SystemExit(f"Batch directory already exists: {batch_dir}")
    batch_dir.mkdir(parents=True)
    return batch_dir


def best_summary_key(run: dict[str, object]) -> tuple[int, int, int, int, int, int]:
    return (
        int(run["threes_along_diameter"]),
        int(run["four_options_within_diameter"]),
        int(run["diameter"] or -1),
        int(run["edge_endpoint_count"]),
        int(run["states"]),
        int(run["open_cells"]),
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run local-only one-player ice-maze hill-climb sessions. Defaults are "
            "set for 50 qualifying edge-endpoint results on 14x14 grids."
        )
    )
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT, help="Number of qualifying results to save.")
    parser.add_argument("--players", type=int, default=DEFAULT_PLAYERS, help="Must be 1 for this local runner.")
    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="Playable board width.")
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help="Playable board height.")
    parser.add_argument("--wall-prob", type=float, default=DEFAULT_WALL_PROBABILITY, help="Initial wall probability.")
    parser.add_argument(
        "--max-walls",
        type=int,
        default=DEFAULT_MAX_WALLS,
        help="Maximum allowed wall cells. Use -1 for no cap.",
    )
    parser.add_argument(
        "--max-changes",
        type=int,
        default=DEFAULT_MAX_CHANGES,
        help="Maximum toggled cells per hill-climb move. 1 is recommended; 2 is exhaustive and slower.",
    )
    parser.add_argument(
        "--max-iterations",
        type=int,
        default=None,
        help="Optional cap on accepted hill-climb moves per session.",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=None,
        help=(
            "Maximum hill-climb attempts to try while looking for saved puzzles. "
            "Defaults to count*20 when edge endpoints are required."
        ),
    )
    parser.add_argument(
        "--allow-interior-endpoints",
        action="store_true",
        help="Save every result instead of requiring both start and end on the grid edge.",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=DEFAULT_RESULTS_DIR,
        help="Local directory where batch result files are written.",
    )
    parser.add_argument("--batch-name", default=None, help="Optional name for the output batch directory.")
    parser.add_argument("--seed", type=int, default=None, help="Optional master seed for reproducible batches.")
    parser.add_argument("--print-board", action="store_true", help="Print each final annotated board.")
    args = parser.parse_args()

    total_cells = args.width * args.height
    if args.count < 1:
        raise SystemExit("--count must be at least 1.")
    if args.players != 1:
        raise SystemExit("This local 14x14 runner is specialized for --players 1.")
    if args.width < 1 or args.height < 1:
        raise SystemExit("--width and --height must be at least 1.")
    if not 0.0 <= args.wall_prob <= 1.0:
        raise SystemExit("--wall-prob must be between 0 and 1.")
    if args.max_walls < -1 or args.max_walls > total_cells:
        raise SystemExit("--max-walls must be -1 or between 0 and width*height.")
    if args.max_changes < 1 or args.max_changes > 2:
        raise SystemExit("--max-changes must be 1 or 2 for this Python test runner.")
    if args.max_iterations is not None and args.max_iterations < 1:
        raise SystemExit("--max-iterations must be at least 1 when provided.")
    if args.max_attempts is not None and args.max_attempts < args.count:
        raise SystemExit("--max-attempts must be at least --count when provided.")
    return args


def main() -> None:
    args = parse_args()
    require_edge_endpoints = not args.allow_interior_endpoints
    max_attempts = args.max_attempts
    if max_attempts is None:
        max_attempts = args.count * 20 if require_edge_endpoints else args.count

    batch_dir = make_batch_dir(
        args.results_dir.resolve(),
        players=args.players,
        width=args.width,
        height=args.height,
        batch_name=args.batch_name,
    )

    master_rng = random.Random(args.seed) if args.seed is not None else None
    candidate_count = count_toggle_candidates(args.width * args.height, args.max_changes)
    config = {
        "count": args.count,
        "players": args.players,
        "width": args.width,
        "height": args.height,
        "wall_probability": args.wall_prob,
        "max_walls": args.max_walls,
        "max_changes": args.max_changes,
        "max_iterations": args.max_iterations,
        "max_attempts": max_attempts,
        "require_edge_endpoints": require_edge_endpoints,
        "toggle_candidates_per_neighborhood": candidate_count,
        "seed": args.seed,
        "local_only": True,
    }
    write_json(batch_dir / "config.json", config)

    print(f"Saving local-only results to {batch_dir}")
    print(
        f"Saving {args.count} one-player {args.width}x{args.height} hill-climb result(s); "
        f"{candidate_count} toggle candidate(s) per neighborhood."
    )
    if require_edge_endpoints:
        print(f"Requiring start and end on the grid edge; trying up to {max_attempts} attempt(s).")

    summaries: list[dict[str, object]] = []
    rejections: list[dict[str, object]] = []
    interrupted = False
    attempts = 0
    try:
        while len(summaries) < args.count and attempts < max_attempts:
            attempts += 1
            seed = master_rng.getrandbits(64) if master_rng is not None else secrets.randbits(64)
            result = run_single_hill_climb(
                width=args.width,
                height=args.height,
                wall_probability=args.wall_prob,
                seed=seed,
                max_walls=args.max_walls,
                max_changes=args.max_changes,
                max_iterations=args.max_iterations,
            )

            if require_edge_endpoints and not result["edge_endpoints"]:
                rejection = {
                    "attempt": attempts,
                    "seed": seed,
                    "difficulty": result["threes_along_diameter"],
                    "diameter": result["diameter"],
                    "walls": result["walls"],
                    "start": result["start"],
                    "end": result["end"],
                    "edge_endpoint_count": result["edge_endpoint_count"],
                }
                rejections.append(rejection)
                print(
                    f"[attempt {attempts}/{max_attempts}] rejected edge_endpoints=no "
                    f"difficulty={result['threes_along_diameter']} diameter={result['diameter']} "
                    f"start={result['start']} end={result['end']}"
                )
                continue

            index = len(summaries) + 1
            run_path = batch_dir / f"run_{index:03d}.json"
            write_json(run_path, result)
            summary = {
                "index": index,
                "attempt": attempts,
                "seed": seed,
                "difficulty": result["threes_along_diameter"],
                "four_options": result["four_options_within_diameter"],
                "diameter": result["diameter"],
                "walls": result["walls"],
                "open_cells": result["open_cells"],
                "start": result["start"],
                "end": result["end"],
                "edge_endpoint_count": result["edge_endpoint_count"],
                "edge_endpoints": result["edge_endpoints"],
                "iterations": result["iterations"],
                "evaluations": result["evaluations"],
                "path": str(run_path),
            }
            summaries.append(summary)

            print(
                f"[{index}/{args.count} attempt={attempts}/{max_attempts}] seed={seed} "
                f"difficulty={result['threes_along_diameter']} "
                f"diameter={result['diameter']} walls={result['walls']} "
                f"edge_endpoints={'yes' if result['edge_endpoints'] else 'no'} "
                f"iterations={result['iterations']} saved={run_path.name}"
            )
            if args.print_board:
                print(result["annotated_board_text"])
                print()
    except KeyboardInterrupt:
        interrupted = True
        print("\nStopped early; writing summary for completed runs.")

    if not interrupted and len(summaries) < args.count:
        print(f"Stopped after {attempts} attempt(s) with {len(summaries)} saved result(s).")

    best = (
        max(
            summaries,
            key=lambda item: best_summary_key(
                {
                    "threes_along_diameter": item["difficulty"],
                    "four_options_within_diameter": item["four_options"],
                    "diameter": item["diameter"],
                    "edge_endpoint_count": item["edge_endpoint_count"],
                    "states": item["open_cells"],
                    "open_cells": item["open_cells"],
                }
            ),
        )
        if summaries
        else None
    )
    summary_doc = {
        "config": config,
        "completed": len(summaries),
        "attempted": attempts,
        "rejected": len(rejections),
        "interrupted": interrupted,
        "best": best,
        "runs": summaries,
        "rejections": rejections,
    }
    write_json(batch_dir / "summary.json", summary_doc)
    print(f"Summary saved to {batch_dir / 'summary.json'}")


if __name__ == "__main__":
    main()
