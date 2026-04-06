import base64
import json
import os
import requests
from dotenv import load_dotenv
load_dotenv()


GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")

OWNER = "mazebench"
REPO = "IceMazeDatabase"
BRANCH = "main"
_DEBUG = False
API_ROOT = f"https://api.github.com/repos/{OWNER}/{REPO}/contents"

session = requests.Session()
session.headers.update({
    "Authorization": f"Bearer {GITHUB_TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
})

def debugging(*args, **kwargs):
    if _DEBUG:
        parts = [repr(a) for a in args]
        parts += [f"{k}={v!r}" for k, v in kwargs.items()]
        print("[DEBUG]", ", ".join(parts))

def check_repo_access():
    url = f"https://api.github.com/repos/{OWNER}/{REPO}"
    resp = session.get(url, timeout=30)
    debugging("DEBUG repo access:", resp.status_code)
    debugging(resp.text[:500])
    if resp.status_code != 200:
        raise RuntimeError(f"Cannot access repo {OWNER}/{REPO}: {resp.status_code} {resp.text}")

def build_path(game_id: str) -> str:
    return f"results/players_2/walls_5/choices_10/{game_id}.json"

def file_exists(path: str) -> bool:
    url = f"{API_ROOT}/{path}"
    resp = session.get(url, params={"ref": BRANCH}, timeout=30)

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
    content_bytes = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    encoded = base64.b64encode(content_bytes).decode("ascii")

    payload = {
        "message": commit_message,
        "content": encoded,
        "branch": BRANCH,
    }

    debugging("DEBUG upload URL:", url)
    debugging("DEBUG branch:", BRANCH)

    resp = session.put(url, json=payload, timeout=30)

    debugging("DEBUG upload status:", resp.status_code)
    debugging("DEBUG upload body:", resp.text[:1000])

    if resp.status_code in (200, 201):
        return resp.json()

    raise RuntimeError(f"Upload failed: {resp.status_code} {resp.text}")

def upload_maze_with_retry(maze_json: dict, max_attempts: int = 20) -> tuple[str, str]:
    for _ in range(max_attempts):
        maze_with_id = dict(maze_json)

        game_id = str(maze_with_id["game_id"])
        path = build_path(game_id)

        if file_exists(path):
            print("Duplicate File")
            raise SystemExit(0)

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
                print("Duplicate File")
                raise SystemExit(0)
            raise

    raise RuntimeError(f"Failed to upload maze after {max_attempts} attempts")

if __name__ == "__main__":
    debugging("DEBUG token loaded?", bool(GITHUB_TOKEN))
    check_repo_access()

    maze = {
        "game_id": "10000",
        "players": 2,
        "walls": 5,
        "choices": 10,
        "maze": {
            "width": 10,
            "height": 10,
            "layout": []
        }
    }

    game_id, uploaded_path = upload_maze_with_retry(maze)
    print(f"Uploaded {uploaded_path} with game_id={game_id}")
