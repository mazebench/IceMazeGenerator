from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv() -> bool:
        candidates = [
            Path.cwd() / ".env",
            Path(__file__).resolve().parent / ".env",
        ]
        loaded = False
        for candidate in candidates:
            if not candidate.exists():
                continue

            for raw_line in candidate.read_text().splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                os.environ.setdefault(key, value)
                loaded = True
        return loaded

from worker.board_symmetry import all_symmetries

load_dotenv()


GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")

OWNER = "mazebench"
REPO = "PuzzleDatabase"
BRANCH = "main"
_DEBUG = False
API_ROOT = f"https://api.github.com/repos/{OWNER}/{REPO}/contents"
GIT_API_ROOT = f"https://api.github.com/repos/{OWNER}/{REPO}/git"

session = None


class DuplicateMazeError(RuntimeError):
    def __init__(self, game_id: str, path: str):
        super().__init__(f"Duplicate maze for game_id {game_id} at {path}")
        self.game_id = game_id
        self.path = path


def get_session():
    global session
    if session is None:
        import requests

        session = requests.Session()
        session.headers.update({
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
    return session

def debugging(*args, **kwargs):
    if _DEBUG:
        parts = [repr(a) for a in args]
        parts += [f"{k}={v!r}" for k, v in kwargs.items()]
        print("[DEBUG]", ", ".join(parts))

def check_repo_access():
    url = f"https://api.github.com/repos/{OWNER}/{REPO}"
    resp = get_session().get(url, timeout=30)
    debugging("DEBUG repo access:", resp.status_code)
    debugging(resp.text[:500])
    if resp.status_code != 200:
        raise RuntimeError(f"Cannot access repo {OWNER}/{REPO}: {resp.status_code} {resp.text}")


def get_git_commit(commit_sha: str) -> dict[str, Any]:
    url = f"{GIT_API_ROOT}/commits/{commit_sha}"
    resp = get_session().get(url, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"Cannot read commit {commit_sha}: {resp.status_code} {resp.text}")
    return resp.json()


def get_branch_head_and_tree() -> tuple[str, str]:
    url = f"{GIT_API_ROOT}/ref/heads/{BRANCH}"
    resp = get_session().get(url, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"Cannot read branch ref {BRANCH}: {resp.status_code} {resp.text}")

    head_sha = resp.json()["object"]["sha"]
    commit = get_git_commit(head_sha)
    return head_sha, commit["tree"]["sha"]


def get_git_tree(tree_sha: str, recursive: bool = False) -> dict[str, Any]:
    url = f"{GIT_API_ROOT}/trees/{tree_sha}"
    params = {"recursive": "1"} if recursive else None
    resp = get_session().get(url, params=params, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"Cannot read tree {tree_sha}: {resp.status_code} {resp.text}")
    return resp.json()


def resolve_tree_path(root_tree_sha: str, path_parts: list[str]) -> str | None:
    tree_sha = root_tree_sha
    for part in path_parts:
        tree = get_git_tree(tree_sha)
        entry = next(
            (
                item
                for item in tree.get("tree", [])
                if item.get("path") == part and item.get("type") == "tree"
            ),
            None,
        )
        if entry is None:
            return None
        tree_sha = entry["sha"]
    return tree_sha


def walk_git_tree_json_paths(tree_sha: str) -> set[str]:
    paths: set[str] = set()
    pending = [(tree_sha, "")]
    while pending:
        current_tree_sha, prefix = pending.pop()
        tree = get_git_tree(current_tree_sha)
        for entry in tree.get("tree", []):
            entry_path = str(entry.get("path", ""))
            if prefix:
                entry_path = f"{prefix}/{entry_path}"

            if entry.get("type") == "tree":
                pending.append((entry["sha"], entry_path))
            elif entry.get("type") == "blob" and entry_path.endswith(".json"):
                paths.add(entry_path)

    return paths


def list_remote_ice_maze_paths() -> set[str]:
    _, root_tree_sha = get_branch_head_and_tree()
    ice_maze_tree_sha = resolve_tree_path(root_tree_sha, ["games", "ice_maze"])
    if ice_maze_tree_sha is None:
        return set()

    tree = get_git_tree(ice_maze_tree_sha, recursive=True)
    if tree.get("truncated"):
        paths = walk_git_tree_json_paths(ice_maze_tree_sha)
    else:
        paths = {
            entry["path"]
            for entry in tree.get("tree", [])
            if entry.get("type") == "blob" and str(entry.get("path", "")).endswith(".json")
        }

    return {
        f"games/ice_maze/{path}"
        for path in paths
    }


def game_key_from_ice_maze_path(path: str) -> str | None:
    parts = Path(path).parts
    if len(parts) < 7 or parts[0] != "games" or parts[1] != "ice_maze":
        return None
    return f"{parts[2]}/{parts[3]}/{Path(path).stem}"


def list_remote_ice_maze_index() -> tuple[set[str], set[str]]:
    paths = list_remote_ice_maze_paths()
    game_keys: set[str] = set()
    for path in paths:
        game_key = game_key_from_ice_maze_path(path)
        if game_key is not None:
            game_keys.add(game_key)
    return paths, game_keys


def normalize_layout_rows(layout: list[str]) -> list[str]:
    if not layout:
        raise ValueError("Maze layout is empty.")

    width = len(layout[0])
    if width == 0:
        raise ValueError("Maze layout rows must be non-empty.")

    normalized: list[str] = []
    for row in layout:
        if len(row) != width:
            raise ValueError("Maze layout rows do not all have the same length.")
        normalized.append("".join("#" if ch == "#" else "." for ch in row))

    total_cells = len(normalized) * width
    if total_cells > 64:
        raise ValueError("Maze layout exceeds 64 cells and cannot be encoded as a 64-bit game_id.")

    return normalized


def annotated_board_to_layout(annotated_board: list[str]) -> list[str]:
    return normalize_layout_rows(annotated_board)


def extract_layout(maze_json: dict[str, Any]) -> list[str]:
    maze = maze_json.get("maze")
    if isinstance(maze, dict):
        layout = maze.get("layout")
        if isinstance(layout, list) and all(isinstance(row, str) for row in layout):
            return normalize_layout_rows(layout)

    annotated_board = maze_json.get("annotated_board")
    if isinstance(annotated_board, list) and all(isinstance(row, str) for row in annotated_board):
        return annotated_board_to_layout(annotated_board)

    annotated_board_text = maze_json.get("annotated_board_text")
    if isinstance(annotated_board_text, str) and annotated_board_text:
        return annotated_board_to_layout(annotated_board_text.splitlines())

    raise ValueError("Maze JSON must contain either maze.layout or an annotated board.")


def wall_bits_from_layout(layout: list[str]) -> int:
    wall_bits = 0
    width = len(layout[0])
    for row_index, row in enumerate(layout):
        for col_index, cell in enumerate(row):
            if cell == "#":
                bit_index = row_index * width + col_index
                wall_bits |= 1 << bit_index
    return wall_bits


def canonical_game_id_from_layout(layout: list[str]) -> int:
    normalized_layout = normalize_layout_rows(layout)
    return min(wall_bits_from_layout(list(variant)) for variant in all_symmetries(normalized_layout))


def derive_difficulty(maze_json: dict[str, Any]) -> int:
    if "difficulty" in maze_json:
        return int(maze_json["difficulty"])
    if "threes_along_diameter" in maze_json:
        return int(maze_json["threes_along_diameter"])
    if "three_plus_options_within_diameter" in maze_json:
        return int(maze_json["three_plus_options_within_diameter"])

    options_along_diameter = maze_json.get("options_along_diameter")
    if isinstance(options_along_diameter, list):
        return sum(1 for option_count in options_along_diameter if option_count >= 3)

    raise ValueError("Maze JSON does not contain a difficulty value.")


def prepare_upload_payload(maze_json: dict[str, Any]) -> dict[str, Any]:
    prepared = dict(maze_json)
    layout = extract_layout(prepared)
    maze_section = prepared.get("maze")
    if not isinstance(maze_section, dict):
        maze_section = {}

    width = int(prepared.get("width", maze_section.get("width", len(layout[0]))))
    height = int(prepared.get("height", maze_section.get("height", len(layout))))

    if width != len(layout[0]) or height != len(layout):
        raise ValueError("Maze dimensions do not match the provided layout.")

    walls = sum(row.count("#") for row in layout)
    difficulty = derive_difficulty(prepared)
    game_id = str(canonical_game_id_from_layout(layout))
    players = int(prepared.get("players", 2))

    prepared["game_id"] = game_id
    prepared["players"] = players
    prepared["width"] = width
    prepared["height"] = height
    prepared["walls"] = walls
    prepared["difficulty"] = difficulty

    prepared = {
        "game_id": prepared["game_id"],
        "width": prepared["width"],
        "height": prepared["height"],
        "players": prepared["players"],
        "diameter": prepared["diameter"],
        "difficulty": prepared["difficulty"],
        "walls": prepared["walls"],
        "open_cells": prepared["open_cells"],
        "states": prepared["states"],
        "start": prepared["start"],
        "end": prepared["end"],
        "path": prepared["path"],
        "annotated_board": prepared["annotated_board"],
        "date": prepared["date"]
    }

    # prepared["maze"] = {
    #     "width": width,
    #     "height": height,
    #     "layout": layout,
    # }
    return prepared


def build_path(maze_json: dict[str, Any]) -> str:
    return (
        f"games/ice_maze/player_{int(maze_json['players'])}"
        f"/size_{int(maze_json['width'])}_{int(maze_json['height'])}"
        f"/walls_{int(maze_json['walls'])}"
        f"/difficulty_{int(maze_json['difficulty'])}"
        f"/{maze_json['game_id']}.json"
    )

def file_exists(path: str) -> bool:
    url = f"{API_ROOT}/{path}"
    resp = get_session().get(url, params={"ref": BRANCH}, timeout=30)

    debugging("DEBUG exists URL:", resp.url)
    debugging("DEBUG exists status:", resp.status_code)

    if resp.status_code == 200:
        return True
    if resp.status_code == 404:
        return False

    raise RuntimeError(
        f"Unexpected GitHub response while checking existence: "
        f"{resp.status_code} {resp.text}"
    )

def upload_new_json(path: str, data: dict, commit_message: str) -> dict:
    url = f"{API_ROOT}/{path}"
    content_bytes = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    encoded = base64.b64encode(content_bytes).decode("ascii")

    payload = {
        "message": commit_message,
        "content": encoded,
        "branch": BRANCH,
    }

    debugging("DEBUG upload URL:", url)
    debugging("DEBUG branch:", BRANCH)

    resp = get_session().put(url, json=payload, timeout=30)

    debugging("DEBUG upload status:", resp.status_code)
    debugging("DEBUG upload body:", resp.text[:1000])

    if resp.status_code in (200, 201):
        return resp.json()

    raise RuntimeError(f"Upload failed: {resp.status_code} {resp.text}")


def upload_json_batch(entries: list[tuple[str, dict[str, Any]]], commit_message: str) -> tuple[str, list[str]]:
    if not entries:
        raise ValueError("Batch must contain at least one JSON file.")

    paths = [path for path, _ in entries]
    if len(paths) != len(set(paths)):
        raise ValueError("Batch contains duplicate upload paths.")

    head_sha, base_tree_sha = get_branch_head_and_tree()
    tree_entries = []
    for path, data in entries:
        content = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        tree_entries.append({
            "path": path,
            "mode": "100644",
            "type": "blob",
            "content": content,
        })

    tree_resp = get_session().post(
        f"{GIT_API_ROOT}/trees",
        json={
            "base_tree": base_tree_sha,
            "tree": tree_entries,
        },
        timeout=60,
    )
    debugging("DEBUG batch tree status:", tree_resp.status_code)
    debugging("DEBUG batch tree body:", tree_resp.text[:1000])
    if tree_resp.status_code != 201:
        raise RuntimeError(f"Batch tree creation failed: {tree_resp.status_code} {tree_resp.text}")

    tree_sha = tree_resp.json()["sha"]
    commit_resp = get_session().post(
        f"{GIT_API_ROOT}/commits",
        json={
            "message": commit_message,
            "tree": tree_sha,
            "parents": [head_sha],
        },
        timeout=60,
    )
    debugging("DEBUG batch commit status:", commit_resp.status_code)
    debugging("DEBUG batch commit body:", commit_resp.text[:1000])
    if commit_resp.status_code != 201:
        raise RuntimeError(f"Batch commit creation failed: {commit_resp.status_code} {commit_resp.text}")

    commit_sha = commit_resp.json()["sha"]
    ref_resp = get_session().patch(
        f"{GIT_API_ROOT}/refs/heads/{BRANCH}",
        json={
            "sha": commit_sha,
            "force": False,
        },
        timeout=30,
    )
    debugging("DEBUG batch ref status:", ref_resp.status_code)
    debugging("DEBUG batch ref body:", ref_resp.text[:1000])
    if ref_resp.status_code != 200:
        raise RuntimeError(f"Batch branch update failed: {ref_resp.status_code} {ref_resp.text}")

    return commit_sha, paths


def upload_maze_with_retry(maze_json: dict, max_attempts: int = 20) -> tuple[str, str]:
    maze_with_id = prepare_upload_payload(maze_json)
    game_id = str(maze_with_id["game_id"])
    path = build_path(maze_with_id)

    for _ in range(max_attempts):
        if file_exists(path):
            raise DuplicateMazeError(game_id, path)

        try:
            result = upload_new_json(
                path=path,
                data=maze_with_id,
                commit_message=f"Add maze result for game_id {game_id}",
            )
            return game_id, result["content"]["path"]

        except RuntimeError as e:
            msg = str(e)
            if "409" in msg or "422" in msg:
                raise DuplicateMazeError(game_id, path) from e
            raise

    raise RuntimeError(f"Failed to upload maze after {max_attempts} attempts")

if __name__ == "__main__":
    debugging("DEBUG token loaded?", bool(GITHUB_TOKEN))
    check_repo_access()

    maze = {
        "players": 2,
        "difficulty": 10,
        "maze": {
            "width": 2,
            "height": 2,
            "layout": [
                "#.",
                ".#",
            ],
        }
    }

    try:
        game_id, uploaded_path = upload_maze_with_retry(maze)
        print(f"Uploaded {uploaded_path} with game_id={game_id}")
    except DuplicateMazeError as exc:
        print(f"Duplicate File: {exc.path} (game_id={exc.game_id})")
