from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from upload_maze import (
    DuplicateMazeError,
    build_path,
    check_repo_access,
    list_remote_ice_maze_index,
    prepare_upload_payload,
    upload_json_batch,
    upload_maze_with_retry,
)

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_UNCHECKED_RESULTS_DIR = REPO_ROOT / "unchecked_results"
DEFAULT_INVALID_UNCHECKED_RESULTS_DIR = REPO_ROOT / "unchecked_results_invalid"


@dataclass
class QueuedUpload:
    queue_path: Path
    payload: dict[str, Any]
    upload_path: str
    game_id: str
    game_key: str
    superseded_queue_paths: list[Path]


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


def remove_queue_file(queue_path: Path, unchecked_results_dir: Path) -> None:
    queue_path.unlink(missing_ok=True)
    prune_empty_parents(queue_path, unchecked_results_dir)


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


def queue_item_rank(item: QueuedUpload) -> tuple[int, int, int, str]:
    return (
        int(item.payload["difficulty"]),
        int(item.payload["diameter"]),
        item.queue_path.stat().st_mtime_ns,
        str(item.queue_path),
    )


def game_key_for_payload(payload: dict[str, Any]) -> str:
    return (
        f"player_{int(payload['players'])}"
        f"/size_{int(payload['width'])}_{int(payload['height'])}"
        f"/{payload['game_id']}"
    )


def load_batch_upload_queue(
    unchecked_results_dir: Path,
    invalid_unchecked_results_dir: Path,
    remote_paths: set[str],
    remote_game_keys: set[str],
) -> tuple[list[QueuedUpload], dict[str, int]]:
    stats = {
        "scanned": 0,
        "duplicate": 0,
        "invalid": 0,
        "local_duplicate_pending": 0,
    }
    candidates_by_game_key: dict[str, list[QueuedUpload]] = {}

    for queue_path in iter_unchecked_result_paths(unchecked_results_dir):
        stats["scanned"] += 1
        try:
            raw_payload = json.loads(queue_path.read_text())
            payload = prepare_upload_payload(raw_payload)
            upload_path = build_path(payload)
            game_id = str(payload["game_id"])
            game_key = game_key_for_payload(payload)
        except (OSError, json.JSONDecodeError) as exc:
            invalid_path = quarantine_invalid_queue_file(
                queue_path,
                unchecked_results_dir,
                invalid_unchecked_results_dir,
            )
            stats["invalid"] += 1
            print(f"Batch uploader: invalid {invalid_path}: {exc}")
            continue
        except (KeyError, TypeError, ValueError) as exc:
            invalid_path = quarantine_invalid_queue_file(
                queue_path,
                unchecked_results_dir,
                invalid_unchecked_results_dir,
            )
            stats["invalid"] += 1
            print(f"Batch uploader: invalid {invalid_path}: {exc}")
            continue

        if upload_path in remote_paths or game_key in remote_game_keys:
            remove_queue_file(queue_path, unchecked_results_dir)
            stats["duplicate"] += 1
            print(f"Batch uploader: duplicate {upload_path} (game_id={game_id})")
            continue

        candidates_by_game_key.setdefault(game_key, []).append(
            QueuedUpload(
                queue_path=queue_path,
                payload=payload,
                upload_path=upload_path,
                game_id=game_id,
                game_key=game_key,
                superseded_queue_paths=[],
            )
        )

    selected_items: list[QueuedUpload] = []
    for candidates in candidates_by_game_key.values():
        selected = max(candidates, key=queue_item_rank)
        selected.superseded_queue_paths = [
            item.queue_path for item in candidates if item.queue_path != selected.queue_path
        ]
        stats["local_duplicate_pending"] += len(selected.superseded_queue_paths)
        selected_items.append(selected)

    selected_items.sort(key=lambda item: (item.queue_path.stat().st_mtime_ns, str(item.queue_path)))
    return selected_items, stats


def upload_queue_batches(
    unchecked_results_dir: Path,
    invalid_unchecked_results_dir: Path,
    batch_size: int = 1000,
) -> dict[str, int]:
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1.")

    unchecked_results_dir = unchecked_results_dir.resolve()
    invalid_unchecked_results_dir = invalid_unchecked_results_dir.resolve()

    check_repo_access()
    print("Batch uploader: indexing existing remote ice maze results...")
    remote_paths, remote_game_keys = list_remote_ice_maze_index()
    print(
        "Batch uploader: found "
        f"{len(remote_paths)} remote path(s) and {len(remote_game_keys)} remote game key(s)."
    )

    queue_items, stats = load_batch_upload_queue(
        unchecked_results_dir=unchecked_results_dir,
        invalid_unchecked_results_dir=invalid_unchecked_results_dir,
        remote_paths=remote_paths,
        remote_game_keys=remote_game_keys,
    )
    stats.update({
        "uploaded": 0,
        "local_duplicate": 0,
        "retry": 0,
        "batches": 0,
    })

    if not queue_items:
        print("Batch uploader: no uploadable queue files remain.")
        return stats

    print(
        "Batch uploader: uploading "
        f"{len(queue_items)} unique queue file(s) in batches of {batch_size}."
    )
    pending_local_duplicates = stats.pop("local_duplicate_pending")
    if pending_local_duplicates:
        print(
            "Batch uploader: "
            f"{pending_local_duplicates} local duplicate file(s) will be removed after upload."
        )

    for batch_start in range(0, len(queue_items), batch_size):
        batch = queue_items[batch_start:batch_start + batch_size]
        batch_number = (batch_start // batch_size) + 1
        commit_message = f"Add {len(batch)} ice maze result"
        if len(batch) != 1:
            commit_message += "s"

        try:
            commit_sha, uploaded_paths = upload_json_batch(
                [(item.upload_path, item.payload) for item in batch],
                commit_message=commit_message,
            )
        except Exception as exc:
            stats["retry"] += len(queue_items) - batch_start
            print(f"Batch uploader: batch {batch_number} failed; retry later: {exc}")
            break

        stats["batches"] += 1
        for item in batch:
            cleanup_paths = [item.queue_path, *item.superseded_queue_paths]
            for cleanup_path in cleanup_paths:
                remove_queue_file(cleanup_path, unchecked_results_dir)
            stats["uploaded"] += 1
            stats["local_duplicate"] += len(item.superseded_queue_paths)
            remote_paths.add(item.upload_path)
            remote_game_keys.add(item.game_key)

        print(
            "Batch uploader: uploaded batch "
            f"{batch_number} with {len(uploaded_paths)} file(s) at commit {commit_sha[:12]}."
        )

    return stats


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
