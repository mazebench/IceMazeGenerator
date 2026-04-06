from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from upload_maze import DuplicateMazeError, build_path, check_repo_access, prepare_upload_payload, upload_maze_with_retry

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_UNCHECKED_RESULTS_DIR = REPO_ROOT / "unchecked_results"
DEFAULT_INVALID_UNCHECKED_RESULTS_DIR = REPO_ROOT / "unchecked_results_invalid"


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def prune_empty_parents(path: Path, root: Path) -> None:
    root = root.resolve()
    parent = path.parent.resolve()
    while parent != root and parent.exists():
        try:
            parent.rmdir()
        except OSError:
            return
        parent = parent.parent


def queue_path_for_payload(payload: dict[str, Any], unchecked_results_dir: Path) -> Path:
    return unchecked_results_dir.resolve() / build_path(payload)


def enqueue_unchecked_maze(result: dict[str, Any], unchecked_results_dir: Path) -> tuple[str, Path, dict[str, Any]]:
    payload = prepare_upload_payload(result)
    queue_path = queue_path_for_payload(payload, unchecked_results_dir)

    if queue_path.exists():
        return ("already_queued", queue_path, payload)

    atomic_write_json(queue_path, payload)
    return ("queued", queue_path, payload)


def iter_unchecked_result_paths(unchecked_results_dir: Path) -> list[Path]:
    unchecked_results_dir = unchecked_results_dir.resolve()
    if not unchecked_results_dir.exists():
        return []

    return sorted(
        (path for path in unchecked_results_dir.rglob("*.json") if path.is_file()),
        key=lambda path: (path.stat().st_mtime_ns, str(path)),
    )


def quarantine_invalid_queue_file(
    queue_path: Path,
    unchecked_results_dir: Path,
    invalid_unchecked_results_dir: Path,
) -> Path:
    unchecked_results_dir = unchecked_results_dir.resolve()
    invalid_unchecked_results_dir = invalid_unchecked_results_dir.resolve()
    try:
        relative_path = queue_path.resolve().relative_to(unchecked_results_dir)
    except ValueError:
        relative_path = Path(queue_path.name)

    invalid_path = invalid_unchecked_results_dir / relative_path
    invalid_path.parent.mkdir(parents=True, exist_ok=True)
    queue_path.replace(invalid_path)
    prune_empty_parents(queue_path, unchecked_results_dir)
    return invalid_path


def process_unchecked_queue_file(
    queue_path: Path,
    unchecked_results_dir: Path,
    invalid_unchecked_results_dir: Path,
) -> tuple[str, str]:
    try:
        payload = json.loads(queue_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        invalid_path = quarantine_invalid_queue_file(
            queue_path,
            unchecked_results_dir,
            invalid_unchecked_results_dir,
        )
        return ("invalid", f"{invalid_path}: {exc}")

    try:
        game_id, uploaded_path = upload_maze_with_retry(payload)
    except DuplicateMazeError as exc:
        queue_path.unlink(missing_ok=True)
        prune_empty_parents(queue_path, unchecked_results_dir)
        return ("duplicate", f"{exc.path} (game_id={exc.game_id})")
    except (KeyError, TypeError, ValueError) as exc:
        invalid_path = quarantine_invalid_queue_file(
            queue_path,
            unchecked_results_dir,
            invalid_unchecked_results_dir,
        )
        return ("invalid", f"{invalid_path}: {exc}")
    except Exception as exc:
        return ("retry", str(exc))

    queue_path.unlink(missing_ok=True)
    prune_empty_parents(queue_path, unchecked_results_dir)
    return ("uploaded", f"{uploaded_path} (game_id={game_id})")


def upload_queue_loop(
    unchecked_results_dir: Path,
    invalid_unchecked_results_dir: Path,
    poll_seconds: float = 1.0,
) -> dict[str, int]:
    unchecked_results_dir = unchecked_results_dir.resolve()
    invalid_unchecked_results_dir = invalid_unchecked_results_dir.resolve()

    repo_checked = False
    stats = {
        "uploaded": 0,
        "duplicate": 0,
        "invalid": 0,
        "retry": 0,
    }

    while True:
        queue_paths = iter_unchecked_result_paths(unchecked_results_dir)
        if not queue_paths:
            time.sleep(poll_seconds)
            continue

        if not repo_checked:
            try:
                check_repo_access()
                repo_checked = True
            except Exception as exc:
                print(f"Uploader: repo access failed: {exc}")
                time.sleep(poll_seconds)
                continue

        for queue_path in queue_paths:
            status, detail = process_unchecked_queue_file(
                queue_path,
                unchecked_results_dir,
                invalid_unchecked_results_dir,
            )
            stats[status] += 1

            if status == "uploaded":
                print(f"Uploader: uploaded {detail}")
            elif status == "duplicate":
                print(f"Uploader: duplicate {detail}")
            elif status == "invalid":
                print(f"Uploader: invalid {detail}")
            else:
                print(f"Uploader: retry later for {queue_path}: {detail}")
                repo_checked = False
                time.sleep(poll_seconds)
                break

    return stats
