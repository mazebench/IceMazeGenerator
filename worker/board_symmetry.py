from __future__ import annotations

from typing import Any, Optional


def normalize_board(board: list[str]) -> tuple[str, ...]:
    if not board:
        raise ValueError("Board is empty.")
    width = len(board[0])
    if any(len(row) != width for row in board):
        raise ValueError("Board rows do not all have the same length.")
    return tuple(board)


def rotate90(board: tuple[str, ...]) -> tuple[str, ...]:
    h = len(board)
    w = len(board[0])
    return tuple(
        "".join(board[h - 1 - r][c] for r in range(h))
        for c in range(w)
    )


def reflect_horizontal(board: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(row[::-1] for row in board)


def all_symmetries(board: list[str]) -> set[tuple[str, ...]]:
    """
    Return all 8 dihedral symmetries:
    4 rotations, and those same 4 rotations after reflection.
    """
    b = normalize_board(board)
    variants: set[tuple[str, ...]] = set()

    cur = b
    for _ in range(4):
        variants.add(cur)
        variants.add(reflect_horizontal(cur))
        cur = rotate90(cur)

    return variants


def extract_board(entry: dict[str, Any]) -> Optional[list[str]]:
    board = entry.get("annotated_board")
    if isinstance(board, list) and all(isinstance(row, str) for row in board):
        return board

    board_text = entry.get("annotated_board_text")
    if isinstance(board_text, str) and board_text:
        return board_text.splitlines()

    return None


def board_already_exists(result: dict[str, Any], existing_results: list[dict[str, Any]]) -> bool:
    new_board = extract_board(result)
    if new_board is None:
        raise SystemExit("Result does not contain a valid annotated_board or annotated_board_text.")

    symmetries = all_symmetries(new_board)

    for entry in existing_results:
        existing_board = extract_board(entry)
        if existing_board is None:
            continue
        try:
            existing_norm = normalize_board(existing_board)
        except ValueError:
            continue
        if existing_norm in symmetries:
            return True

    return False