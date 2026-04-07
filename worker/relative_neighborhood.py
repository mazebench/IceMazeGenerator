#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


WIDTH = 8
HEIGHT = 8
PLAYERS = 2
MAX_NEIGHBORHOOD_SIZE = 1_000_000
WORKER_DIR = Path(__file__).resolve().parent
DEFAULT_SOURCE = WORKER_DIR / "game_id_neighborhood.cpp"
DEFAULT_BINARY = Path(tempfile.gettempdir()) / "ice_maze_game_id_neighborhood"

__all__ = [
    "analyze_game_id_neighborhood",
    "expected_neighborhood_size",
    "relative_neighborhood_difficulties",
    "score_game_id",
]


def compile_if_needed(source: Path = DEFAULT_SOURCE, binary: Path = DEFAULT_BINARY) -> None:
    dependencies = [source]
    solver_impl = source.with_name("ice_maze_solver.cpp")
    if solver_impl.exists():
        dependencies.append(solver_impl)

    latest_dependency_mtime = max(path.stat().st_mtime for path in dependencies)
    if binary.exists() and binary.stat().st_mtime >= latest_dependency_mtime:
        return

    cmd = [
        "g++",
        "-O3",
        "-march=native",
        "-std=c++20",
        str(source),
        "-o",
        str(binary),
    ]
    subprocess.run(cmd, check=True)


def expected_neighborhood_size(bit_change_amt: int, *, width: int = WIDTH, height: int = HEIGHT) -> int:
    total_cells = width * height
    if bit_change_amt < 0 or bit_change_amt > total_cells:
        raise ValueError(f"bit_change_amt must be between 0 and {total_cells}.")
    return math.comb(total_cells, bit_change_amt)


def _validated_game_id(game_id: int, *, width: int, height: int) -> int:
    game_id = int(game_id)
    total_cells = width * height

    if game_id < 0:
        raise ValueError("game_id must be non-negative.")
    if game_id >= (1 << 64):
        raise ValueError("game_id must fit inside an unsigned 64-bit integer.")
    if total_cells < 64 and (game_id >> total_cells) != 0:
        raise ValueError(f"game_id uses bits outside the {width}x{height} board.")

    return game_id


def _run_helper(
    *args: str,
    source: Path = DEFAULT_SOURCE,
    binary: Path = DEFAULT_BINARY,
) -> dict[str, Any]:
    compile_if_needed(source=source, binary=binary)

    cmd = [str(binary.resolve()), *args]
    proc = subprocess.run(cmd, check=True, capture_output=True, text=True)

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Neighborhood helper returned invalid JSON: {exc}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        ) from exc

    if not isinstance(payload, dict):
        raise RuntimeError("Neighborhood helper returned a non-object JSON payload.")
    return payload


def score_game_id(
    game_id: int,
    *,
    width: int = WIDTH,
    height: int = HEIGHT,
    players: int = PLAYERS,
    source: Path = DEFAULT_SOURCE,
    binary: Path = DEFAULT_BINARY,
) -> int:
    validated_game_id = _validated_game_id(game_id, width=width, height=height)
    payload = _run_helper(
        "score_json",
        str(width),
        str(height),
        str(validated_game_id),
        str(players),
        source=source,
        binary=binary,
    )
    return int(payload["difficulty"])


def analyze_game_id_neighborhood(
    game_id: int,
    bit_change_amt: int,
    *,
    width: int = WIDTH,
    height: int = HEIGHT,
    players: int = PLAYERS,
    max_neighbors: int = MAX_NEIGHBORHOOD_SIZE,
    source: Path = DEFAULT_SOURCE,
    binary: Path = DEFAULT_BINARY,
) -> dict[str, Any]:
    if players < 1:
        raise ValueError("players must be at least 1.")
    if max_neighbors < 1:
        raise ValueError("max_neighbors must be at least 1.")

    validated_game_id = _validated_game_id(game_id, width=width, height=height)
    neighbor_count = expected_neighborhood_size(bit_change_amt, width=width, height=height)
    if neighbor_count > max_neighbors:
        raise ValueError(
            "Requested neighborhood is too large to materialize "
            f"({neighbor_count:,} boards > max_neighbors={max_neighbors:,})."
        )

    payload = _run_helper(
        "neighborhood_json",
        str(width),
        str(height),
        str(validated_game_id),
        str(bit_change_amt),
        str(players),
        source=source,
        binary=binary,
    )

    neighborhood_raw = payload.get("neighborhood")
    if not isinstance(neighborhood_raw, dict):
        raise RuntimeError("Neighborhood helper did not return a neighborhood object.")

    neighborhood = {int(key): int(value) for key, value in neighborhood_raw.items()}
    return {
        "game_id": validated_game_id,
        "difficulty": int(payload["difficulty"]),
        "bit_changes": int(payload["bit_changes"]),
        "neighbor_count": neighbor_count,
        "neighborhood": neighborhood,
    }


def relative_neighborhood_difficulties(
    game_id: int,
    bit_change_amt: int,
    *,
    width: int = WIDTH,
    height: int = HEIGHT,
    players: int = PLAYERS,
    max_neighbors: int = MAX_NEIGHBORHOOD_SIZE,
    source: Path = DEFAULT_SOURCE,
    binary: Path = DEFAULT_BINARY,
) -> dict[int, int]:
    analysis = analyze_game_id_neighborhood(
        game_id,
        bit_change_amt,
        width=width,
        height=height,
        players=players,
        max_neighbors=max_neighbors,
        source=source,
        binary=binary,
    )
    return analysis["neighborhood"]


def _parse_int(value: str) -> int:
    return int(value, 0)



if __name__ == "__main__":

    buckets = {}
    visited = set()
    visited.add(622694186533068937)

    import json

    on = 0
    while visited:
        on += 1
        if on % 10 == 0:
            print(len(visited))
            if on % 100 == 0:
                print("-",on)
                sorted_dict = dict(sorted(buckets.items(), reverse=True))
                # print(sorted_dict)
                sorted_dict = {str(i):list(j) for i,j in sorted_dict.items()}
                sorted_dict["todo"] = list(visited)
                with open("teeming.json", "w") as f:
                    json.dump(sorted_dict, f, indent=1)

        game_id = visited.pop()

        analysis = analyze_game_id_neighborhood(game_id, 2)
        analysis["neighborhood"] = dict(
            sorted(
                ((k, v) for k, v in analysis["neighborhood"].items() if v >= 40),
                key=lambda item: item[1]
            )
        )
        # print(json.dumps(analysis, indent=4))

        for board,amt in analysis["neighborhood"].items():
            if amt not in buckets:
                buckets[amt] = set()
            if board not in buckets[amt]:
                buckets[amt].add(board)
                visited.add(board)


    print("-",on)
    sorted_dict = dict(sorted(buckets.items(), reverse=True))
    # print(sorted_dict)
    sorted_dict = {str(i):list(j) for i,j in sorted_dict.items()}
    sorted_dict["todo"] = list(visited)
    with open("teeming.json", "w") as f:
        json.dump(sorted_dict, f, indent=2)

    # print(json.loads(buckets, indent=4))

    # difficulty = analysis["difficulty"]
    # neighbors = relative_neighborhood_difficulties(game_id, 2)
    # print(json.dumps(neighbors, indent=4))



# 1 bit change
# {
#     "game_id": 622694186533068937,
#     "difficulty": 59,
#     "bit_changes": 1,
#     "neighbor_count": 64,
#     "neighborhood": {
#         "623257136486490249": 35,
#         "622834924021424265": 36,
#         "622694186533069193": 37,
#         "622694185459327113": 39,
#         "613686987278327945": 39,
#         "622694186533069961": 41,
#         "624945986346754185": 41,
#         "622694186533068941": 43,
#         "5234380204960456841": 45,
#         "640708585042550921": 46,
#         "9846066223387844745": 47,
#         "766809374608924809": 50,
#         "694751780570996873": 51,
#         "622694736288882825": 54,
#         "622975661509779593": 54,
#         "910924562684780681": 54,
#         "622694461410975881": 59
#     }
# }

# 2 Bit Changes
# {
#     "game_id": 622694186533068937,
#     "difficulty": 59,
#     "bit_changes": 2,
#     "neighbor_count": 2016,
#     "neighborhood": {
#         "623257136486490253": 35,
#         "622834924021424521": 35,
#         "623257135412748425": 35,
#         "623257411364397193": 35,
#         "623257686242304137": 35,
#         "623538611463200905": 35,
#         "695314730524418185": 35,
#         "767372324562346121": 35,
#         "911487512638201993": 35,
#         "631701385787809929": 35,
#         "757802175354183817": 35,
#         "901917363430039689": 35,
#         "622694185459328137": 36,
#         "624946536102568073": 36,
#         "46233983985459337": 36,
#         "625086723835109513": 36,
#         "640849322530906249": 36,
#         "5234520942448812169": 36,
#         "625227461323464841": 36,
#         "913176362498465929": 36,
#         "5378495393036312713": 36,
#         "622694461410976137": 37,
#         "624945986346754441": 37,
#         "640708585042551177": 37,
#         "5234380204960457097": 37,
#         "622764555277246601": 37,
#         "769061174422610057": 37,
#         "604679788023586953": 37,
#         "784823773118406793": 37,
#         "5306437798998384777": 37,
#         "9990181411463700617": 37,
#         "622694185459327117": 38,
#         "622694186533070473": 38,
#         "622694187606810761": 38,
#         "586665939269918857": 38,
#         "9846066773143658633": 38,
#         "712766179080478857": 38,
#         "9846066222314102921": 39,
#         "613687262156234889": 39,
#         "627198335916253321": 39,
#         "613687537034141833": 39,
#         "2928537745502576777": 39,
#         "615938787092013193": 39,
#         "9918123817425772681": 39,
#         "622694736288883849": 40,
#         "1775616240895729801": 40,
#         "5234380754716270729": 40,
#         "9846206960876200073": 40,
#         "5234661679937167497": 40,
#         "5522610581112168585": 40,
#         "622694186533069960": 41,
#         "622694186533069963": 41,
#         "622694186533069965": 41,
#         "622694186533070217": 41,
#         "9846066223387845001": 41,
#         "622694461410976905": 41,
#         "622975661509780617": 41,
#         "694751780570997897": 41,
#         "766809374608925833": 41,
#         "910924562684781705": 41,
#         "624946261224661129": 41,
#         "640709134798364809": 41,
#         "586806127002460297": 41,
#         "640990060019261577": 41,
#         "642960384856236169": 41,
#         "5236632004774142089": 41,
#         "928938961194262665": 41,
#         "622694736288882829": 42,
#         "622975660436037769": 42,
#         "9846347698364555401": 42,
#         "693625880664154249": 42,
#         "10134296599539556489": 42,
#         "622694461410975885": 43,
#         "622975661509779597": 43,
#         "694751780570996877": 43,
#         "766809374608924813": 43,
#         "910924562684780685": 43,
#         "622834922947682441": 45,
#         "5234380479838363785": 45,
#         "5252394603469938825": 45,
#         "14457752241815232649": 45,
#         "640708859920457865": 46,
#         "694752330326810761": 46,
#         "9848318023201529993": 46,
#         "9864080621897326729": 46,
#         "9846066498265751689": 47,
#         "622976211265593481": 49,
#         "910925112440594569": 49,
#         "766809649486831753": 50,
#         "766809924364738697": 50,
#         "1055039750760636553": 50,
#         "694751779497255049": 51,
#         "694752055448903817": 51,
#         "766809373535182985": 52,
#         "910924561611038857": 52,
#         "695033255547707529": 52,
#         "767090849585635465": 52,
#         "982982156722708617": 52,
#         "911206037661491337": 53,
#         "838866968646852745": 53,
#         "622975936387686537": 54,
#         "910924837562687625": 54,
#         "622835473777238153": 54,
#         "622695011166789769": 59,
#         "622835198899331209": 59
#     }
# }
# (venv) jpappas@Jonathans-MacBook-Pro worker %
