#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from unchecked_results import (
    DEFAULT_INVALID_UNCHECKED_RESULTS_DIR,
    DEFAULT_UNCHECKED_RESULTS_DIR,
    enqueue_unchecked_maze,
    process_unchecked_queue_file,
)
from upload_maze import canonical_game_id_from_layout, check_repo_access
from worker.run_hillclimb import (
    DEFAULT_BINARY,
    DEFAULT_SOURCE,
    HEIGHT,
    MAX_CHANGES,
    MAX_THREADS,
    MIN_RESULT,
    PLAYERS,
    WIDTH,
    compile_if_needed,
    run_one_from_board,
)

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_INPUT_DIR = REPO_ROOT / "old_8_8_results"


@dataclass(frozen=True)
class SourceBoard:
    canonical_id: str
    board: tuple[str, ...]
    wall_count: int
    source_path: Path
    entry_index: int


def normalize_annotated_rows(rows: list[str]) -> list[str]:
    if not rows:
        raise ValueError("annotated_board is empty.")

    width = len(rows[0])
    if width == 0:
        raise ValueError("annotated_board rows must be non-empty.")

    normalized: list[str] = []
    for row in rows:
        if len(row) != width:
            raise ValueError("annotated_board rows do not all have the same length.")
        normalized.append("".join("#" if ch == "#" else "." for ch in row))
    return normalized


def has_full_wall_border(board: list[str]) -> bool:
    if len(board) < 3 or len(board[0]) < 3:
        return False
    if any(ch != "#" for ch in board[0]) or any(ch != "#" for ch in board[-1]):
        return False
    return all(row[0] == "#" and row[-1] == "#" for row in board)


def extract_raw_annotated_rows(entry: dict[str, Any]) -> list[str]:
    annotated_board = entry.get("annotated_board")
    if isinstance(annotated_board, list) and all(isinstance(row, str) for row in annotated_board):
        return annotated_board

    annotated_board_text = entry.get("annotated_board_text")
    if isinstance(annotated_board_text, str) and annotated_board_text:
        rows = annotated_board_text.splitlines()
        if rows:
            return rows

    raise ValueError("Entry does not contain an annotated board.")


def extract_playable_board(entry: dict[str, Any], width: int, height: int) -> list[str]:
    board = normalize_annotated_rows(extract_raw_annotated_rows(entry))
    if has_full_wall_border(board):
        board = [row[1:-1] for row in board[1:-1]]

    if len(board) != height or any(len(row) != width for row in board):
        raise ValueError(
            f"Expected a {width}x{height} playable board after border stripping, "
            f"got {len(board[0]) if board else 0}x{len(board)}."
        )
    return board


def load_old_entries(input_dir: Path) -> tuple[list[SourceBoard], dict[str, int]]:
    files_seen = 0
    entries_seen = 0
    unique_by_id: dict[str, SourceBoard] = {}

    for path in sorted(input_dir.rglob("*.json")):
        files_seen += 1
        data = json.loads(path.read_text())
        if not isinstance(data, list):
            raise SystemExit(f"{path} must contain a JSON list.")

        for entry_index, entry in enumerate(data):
            if not isinstance(entry, dict):
                raise SystemExit(f"{path} entry {entry_index} is not a JSON object.")
            entries_seen += 1
            try:
                board = extract_playable_board(entry, width=WIDTH, height=HEIGHT)
            except ValueError as exc:
                raise SystemExit(f"{path} entry {entry_index}: {exc}") from exc
            canonical_id = str(canonical_game_id_from_layout(board))
            unique_by_id.setdefault(
                canonical_id,
                SourceBoard(
                    canonical_id=canonical_id,
                    board=tuple(board),
                    wall_count=sum(row.count("#") for row in board),
                    source_path=path,
                    entry_index=entry_index,
                ),
            )

    boards = sorted(
        unique_by_id.values(),
        key=lambda source_board: (source_board.wall_count, source_board.canonical_id),
    )
    stats = {
        "files_seen": files_seen,
        "entries_seen": entries_seen,
        "unique_boards": len(boards),
        "duplicate_boards": entries_seen - len(boards),
    }
    return boards, stats


def relative_to_repo(path: Path) -> Path:
    try:
        return path.resolve().relative_to(REPO_ROOT)
    except ValueError:
        return path.resolve()


def process_board(
    source_board: SourceBoard,
    args: argparse.Namespace,
    upload_enabled: bool,
) -> tuple[str, dict[str, Any], bool]:
    max_walls = source_board.wall_count if args.max_walls is None else args.max_walls
    result = run_one_from_board(
        binary=args.binary,
        board_lines=list(source_board.board),
        players=args.players,
        max_walls=max_walls,
        max_changes=args.max_changes,
        max_threads=args.max_threads,
    )
    difficulty = int(result["threes_along_diameter"])

    if difficulty <= args.min_difficulty:
        return (
            f"skip difficulty={difficulty} threshold>{args.min_difficulty}",
            {"difficulty": difficulty, "status": "below_threshold"},
            upload_enabled,
        )

    if args.dry_run:
        return (
            f"qualifies difficulty={difficulty} dry-run",
            {"difficulty": difficulty, "status": "dry_run"},
            upload_enabled,
        )

    queue_status, queue_path, payload = enqueue_unchecked_maze(
        result,
        unchecked_results_dir=args.unchecked_dir,
    )
    detail = {
        "difficulty": difficulty,
        "game_id": payload["game_id"],
        "queue_path": queue_path,
        "queue_status": queue_status,
    }

    if args.queue_only or not upload_enabled:
        detail["status"] = "queued_only"
        return (
            f"{queue_status} {relative_to_repo(queue_path)} "
            f"(difficulty={difficulty}, game_id={payload['game_id']})",
            detail,
            upload_enabled,
        )

    upload_status, upload_detail = process_unchecked_queue_file(
        queue_path,
        unchecked_results_dir=args.unchecked_dir,
        invalid_unchecked_results_dir=args.invalid_unchecked_dir,
    )
    detail["status"] = upload_status
    detail["upload_detail"] = upload_detail

    if upload_status == "retry":
        return (
            f"queued {relative_to_repo(queue_path)} but upload failed: {upload_detail}",
            detail,
            False,
        )

    return (
        f"{upload_status} {upload_detail} (difficulty={difficulty}, game_id={payload['game_id']})",
        detail,
        upload_enabled,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Scan old_8_8_results, extract unique 8x8 wall layouts from padded "
            "annotated boards, hill-climb each layout locally, and queue/upload "
            "results whose difficulty is greater than a threshold."
        )
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=DEFAULT_INPUT_DIR,
        help="Directory that contains the old JSON result files.",
    )
    parser.add_argument(
        "--players",
        type=int,
        default=PLAYERS,
        help="Number of synchronized players to solve for.",
    )
    parser.add_argument(
        "--max-walls",
        type=int,
        default=None,
        help="Override the max_walls cap used during hill-climbing. Defaults to each source board's wall count.",
    )
    parser.add_argument(
        "--max-changes",
        type=int,
        default=MAX_CHANGES,
        help="Maximum number of cell toggles per hill-climb move.",
    )
    parser.add_argument(
        "--max-threads",
        type=int,
        default=MAX_THREADS,
        help="Maximum worker threads for neighborhood evaluation. Use -1 for all available threads.",
    )
    parser.add_argument(
        "--min-difficulty",
        type=int,
        default=MIN_RESULT,
        help='Only keep results whose difficulty is strictly greater than this value. Default: 35 means keep 36+.',
    )
    parser.add_argument(
        "--start-index",
        type=int,
        default=0,
        help="Skip this many unique extracted boards before processing.",
    )
    parser.add_argument(
        "--max-boards",
        type=int,
        default=None,
        help="Process at most this many unique extracted boards.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run the hill-climber and print what would be uploaded, without queueing or uploading anything.",
    )
    parser.add_argument(
        "--queue-only",
        action="store_true",
        help="Queue qualifying results in unchecked_results but do not upload them in this run.",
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
        "--unchecked-dir",
        type=Path,
        default=DEFAULT_UNCHECKED_RESULTS_DIR,
        help="Directory used as the on-disk queue for unchecked maze JSON files.",
    )
    parser.add_argument(
        "--invalid-unchecked-dir",
        type=Path,
        default=DEFAULT_INVALID_UNCHECKED_RESULTS_DIR,
        help="Directory where invalid queued JSON files are quarantined.",
    )
    args = parser.parse_args()

    if args.players < 1:
        raise SystemExit("--players must be at least 1.")
    if args.max_boards is not None and args.max_boards < 1:
        raise SystemExit("--max-boards must be at least 1 when provided.")
    if args.start_index < 0:
        raise SystemExit("--start-index must be at least 0.")
    if args.dry_run and args.queue_only:
        raise SystemExit("--dry-run and --queue-only cannot be used together.")

    args.input_dir = args.input_dir.resolve()
    args.source = args.source.resolve()
    args.binary = args.binary.resolve()
    args.unchecked_dir = args.unchecked_dir.resolve()
    args.invalid_unchecked_dir = args.invalid_unchecked_dir.resolve()
    return args


def main() -> None:
    args = parse_args()

    if not args.input_dir.exists():
        raise SystemExit(f"Input directory does not exist: {args.input_dir}")

    compile_if_needed(args.source, args.binary)

    boards, discovery_stats = load_old_entries(args.input_dir)
    selected_boards = boards[args.start_index:]
    if args.max_boards is not None:
        selected_boards = selected_boards[:args.max_boards]

    print(
        "Discovered "
        f"{discovery_stats['entries_seen']} entries across {discovery_stats['files_seen']} files; "
        f"{discovery_stats['unique_boards']} unique boards after symmetry dedupe."
    )

    if not selected_boards:
        print("No boards selected for processing.")
        return

    upload_enabled = not args.dry_run and not args.queue_only
    if upload_enabled:
        check_repo_access()

    stats = {
        "processed": 0,
        "below_threshold": 0,
        "dry_run": 0,
        "queued": 0,
        "already_queued": 0,
        "uploaded": 0,
        "duplicate": 0,
        "invalid": 0,
        "retry": 0,
        "errors": 0,
    }

    total = len(selected_boards)
    print("FOO!", total)
    for index, source_board in enumerate(selected_boards, start=1):
        stats["processed"] += 1
        source_label = (
            f"{relative_to_repo(source_board.source_path)}"
            f"[{source_board.entry_index}]"
        )

        try:
            message, detail, upload_enabled = process_board(
                source_board,
                args,
                upload_enabled=upload_enabled,
            )
        except Exception as exc:
            stats["errors"] += 1
            print(f"[{index}/{total}] {source_label} error: {exc}")
            continue

        status = detail["status"]
        if status in stats:
            stats[status] += 1
        if detail.get("queue_status") in ("queued", "already_queued"):
            stats[detail["queue_status"]] += 1

        print(
            f"[{index}/{total}] {source_label} walls={source_board.wall_count} "
            f"board_id={source_board.canonical_id} -> {message}"
        )

    print("\nSummary")
    print(f"Processed: {stats['processed']} / {total}")
    print(f"Below threshold: {stats['below_threshold']}")
    print(f"Dry-run qualifiers: {stats['dry_run']}")
    print(f"Queued: {stats['queued']}")
    print(f"Already queued: {stats['already_queued']}")
    print(f"Uploaded: {stats['uploaded']}")
    print(f"Duplicates on upload: {stats['duplicate']}")
    print(f"Invalid queue files: {stats['invalid']}")
    print(f"Upload retries: {stats['retry']}")
    print(f"Errors: {stats['errors']}")


if __name__ == "__main__":
    main()
