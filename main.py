#!/usr/bin/env python3
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from unchecked_results import (
    DEFAULT_INVALID_UNCHECKED_RESULTS_DIR,
    DEFAULT_UNCHECKED_RESULTS_DIR,
    enqueue_unchecked_maze,
    upload_queue_batches,
    upload_queue_loop,
)
from worker.run_hillclimb import (
    DEFAULT_BINARY,
    DEFAULT_RESULTS_DIR,
    DEFAULT_SOURCE,
    HEIGHT,
    MAX_CHANGES,
    MAX_THREADS,
    MAX_WALLS,
    MIN_RESULT,
    PLAYERS,
    WIDTH,
    iter_hillclimb_runs,
)


def should_upload(outcome: dict, min_result: int) -> bool:
    if outcome["save_status"] == "saved":
        return True
    if outcome["save_status"] == "not_saved":
        return outcome["result"]["threes_along_diameter"] >= min_result
    return False


def start_uploader_subprocess(args: argparse.Namespace) -> subprocess.Popen[str]:
    cmd = [
        sys.executable,
        "-u",
        str(Path(__file__).resolve()),
        "--mode",
        "upload-queue",
        "--unchecked-dir",
        str(args.unchecked_dir),
        "--invalid-unchecked-dir",
        str(args.invalid_unchecked_dir),
        "--upload-poll-seconds",
        str(args.upload_poll_seconds),
    ]
    return subprocess.Popen(cmd, cwd=str(Path(__file__).resolve().parent))


def stop_uploader_subprocess(uploader_proc: subprocess.Popen[str] | None) -> None:
    if uploader_proc is None or uploader_proc.poll() is not None:
        return

    uploader_proc.terminate()
    try:
        uploader_proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        uploader_proc.kill()
        uploader_proc.wait(timeout=5)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Run the hill-climb maze generator, queue qualifying results in "
            "unchecked_results, and upload them from a separate worker."
        )
    )
    parser.add_argument(
        "--mode",
        choices=("both", "generate", "upload-queue", "upload-queue-batch"),
        default="both",
        help="Run the generator, the queue uploader, batch queue uploader, or both together.",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=None,
        help="Total number of mazes to generate. Omit to keep running until interrupted.",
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
        help="Minimum difficulty required before a result is queued for upload.",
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
    parser.add_argument(
        "--upload-poll-seconds",
        type=float,
        default=1.0,
        help="How long the uploader waits before checking the queue again when idle.",
    )
    parser.add_argument(
        "--upload-batch-size",
        type=int,
        default=1000,
        help="Number of queued JSON files to upload per batch commit in upload-queue-batch mode.",
    )
    args = parser.parse_args()

    if args.count is not None and args.count < 1:
        raise SystemExit("--count must be at least 1.")
    if args.players < 1:
        raise SystemExit("--players must be at least 1.")
    if args.upload_poll_seconds <= 0:
        raise SystemExit("--upload-poll-seconds must be greater than 0.")
    if args.upload_batch_size < 1:
        raise SystemExit("--upload-batch-size must be at least 1.")

    if args.mode == "upload-queue":
        try:
            upload_queue_loop(
                unchecked_results_dir=args.unchecked_dir,
                invalid_unchecked_results_dir=args.invalid_unchecked_dir,
                poll_seconds=args.upload_poll_seconds,
            )
        except KeyboardInterrupt:
            print("\nStopped uploader loop.")
        return

    if args.mode == "upload-queue-batch":
        try:
            stats = upload_queue_batches(
                unchecked_results_dir=args.unchecked_dir,
                invalid_unchecked_results_dir=args.invalid_unchecked_dir,
                batch_size=args.upload_batch_size,
            )
        except KeyboardInterrupt:
            print("\nStopped batch uploader.")
            return

        print("\nBatch upload summary")
        print(f"Scanned: {stats['scanned']}")
        print(f"Uploaded: {stats['uploaded']}")
        print(f"Batch commits: {stats['batches']}")
        print(f"Remote duplicates removed: {stats['duplicate']}")
        print(f"Local duplicates removed: {stats['local_duplicate']}")
        print(f"Invalid queue files: {stats['invalid']}")
        print(f"Queued for retry: {stats['retry']}")
        return

    generated = 0
    queued = 0
    already_queued = 0
    interrupted = False
    uploader_proc: subprocess.Popen[str] | None = None

    if args.mode == "both":
        uploader_proc = start_uploader_subprocess(args)
        print(f"Started uploader process (pid={uploader_proc.pid}).")

    try:
        for outcome in iter_hillclimb_runs(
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
            min_result=args.min_result,
            emit_progress=True,
        ):
            generated += 1
            if not should_upload(outcome, args.min_result):
                continue

            if uploader_proc is not None and uploader_proc.poll() is not None:
                print("Uploader process exited unexpectedly. Restarting it.")
                uploader_proc = start_uploader_subprocess(args)
                print(f"Started uploader process (pid={uploader_proc.pid}).")

            queue_status, queue_path, payload = enqueue_unchecked_maze(
                outcome["result"],
                unchecked_results_dir=args.unchecked_dir,
            )

            try:
                relative_queue_path = queue_path.relative_to(args.unchecked_dir.resolve())
            except ValueError:
                relative_queue_path = queue_path

            if queue_status == "queued":
                queued += 1
                print(
                    f"Queued {relative_queue_path} "
                    f"(game_id={payload['game_id']}, players={payload['players']})"
                )
            else:
                already_queued += 1
                print(
                    f"Already queued {relative_queue_path} "
                    f"(game_id={payload['game_id']}, players={payload['players']})"
                )
    except KeyboardInterrupt:
        interrupted = True
        print(
            f"\nStopped after generating {generated} maze(s) "
            f"and queueing {queued} new maze(s)."
        )
    finally:
        stop_uploader_subprocess(uploader_proc)

    if not interrupted:
        print(
            f"Finished after generating {generated} maze(s), "
            f"queueing {queued} new maze(s), and skipping {already_queued} already queued maze(s)."
        )


if __name__ == "__main__":
    main()
