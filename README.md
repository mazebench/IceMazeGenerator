# Ice Maze Generator

This repository generates candidate ice-maze puzzle boards, scores them with a native hill-climbing optimizer, deduplicates them by board symmetry, and optionally uploads qualifying results into the [`mazebench/PuzzleDatabase`](https://github.com/mazebench/PuzzleDatabase) repository.

This repo is a local worker for a larger maze dataset pipeline.

## Requirements

- Python 3.10+ recommended
- `g++` with C++20 support
- A GitHub token with access to `mazebench/PuzzleDatabase` if you want to upload

Python dependencies:

```bash
pip install -r requirements.txt
```

## Setup

Create a `.env` file in the repo root with your GitHub token if you plan to upload:

```bash
GITHUB_TOKEN=your_token_here
```

`python-dotenv` is supported, but the code also falls back to reading `.env` manually.

## Quick Start

Generate mazes, queue good results locally, and upload them in the same run:

```bash
python3 main.py --mode both --count 100
```

Generate mazes but do not upload them yet:

```bash
python3 main.py --mode generate --count 100
```

Run only the queue uploader against previously generated files:

```bash
python3 main.py --mode upload-queue
```

Useful tuning flags:

- `--players`: number of synchronized players to solve for
- `--width`, `--height`: playable board size
- `--wall-prob`: random starting wall density
- `--max-walls`: cap on wall cells, or `-1` for no cap
- `--max-changes`: hill-climb neighborhood size
- `--max-threads`: thread count for neighborhood evaluation
- `--min-result`: minimum difficulty required before a result is queued

See all options with:

```bash
python3 main.py --help
```

## Lower-Level Worker

`worker/run_hillclimb.py` is the lower-level runner around the native optimizer. It is useful when you want to test the hill-climber directly without the queue/upload orchestration in `main.py`.

Example:

```bash
python3 worker/run_hillclimb.py --count 10 --players 2 --width 8 --height 8
```

## Local 14x14 One-Player Tests

The native C++ hill-climber uses a 64-cell bitboard, so it cannot run 14x14 boards directly. For local-only one-player 14x14 experiments, use the dedicated Python runner:

```bash
python3 local_14x14_hillclimb.py --count 50
```

By default, this saves only puzzles whose final start and end are both on the edge of the grid. It writes qualifying runs under `local_hillclimb_results/` and does not queue or upload anything. Use `--allow-interior-endpoints` if you want to save every run instead.
