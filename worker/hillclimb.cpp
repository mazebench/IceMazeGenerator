#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <cstdint>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <mutex>
#include <numeric>
#include <stdexcept>
#include <string>
#include <thread>
#include <unordered_map>
#include <utility>
#include <vector>

using namespace std;

// Pull in the frozen solver implementation.
#include "ice_maze_solver.cpp"

namespace ice_evo {

struct XorShift64 {
    uint64_t s;
    explicit XorShift64(uint64_t seed = 0x9E3779B97F4A7C15ULL) : s(seed ? seed : 0x9E3779B97F4A7C15ULL) {}
    uint64_t next_u64() {
        uint64_t x = s;
        x ^= x << 7;
        x ^= x >> 9;
        x ^= x << 8;
        s = x;
        return x;
    }
    int next_int(int bound) { return bound <= 1 ? 0 : int(next_u64() % uint64_t(bound)); }
    double next_double() { return (next_u64() >> 11) * (1.0 / 9007199254740992.0); }
};

string json_escape(const string& s) {
    string out;
    out.reserve(s.size() + 8);
    for (unsigned char ch : s) {
        switch (ch) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (ch < 0x20) {
                    const char* hex = "0123456789abcdef";
                    out += "\\u00";
                    out += hex[ch >> 4];
                    out += hex[ch & 15];
                } else {
                    out += char(ch);
                }
        }
    }
    return out;
}

using WallBits = uint64_t;
static constexpr int MAX_BITBOARD_CELLS = 64;

inline WallBits bit_for(int idx) {
    return WallBits{1} << idx;
}

int count_walls(WallBits wall_bits) {
    return std::popcount(wall_bits);
}

vector<string> wall_bits_to_board(int W, int H, WallBits wall_bits) {
    vector<string> board(H, string(W, '.'));
    const int total_cells = W * H;
    for (int idx = 0; idx < total_cells; ++idx) {
        if ((wall_bits & bit_for(idx)) != 0) {
            board[idx / W][idx % W] = '#';
        }
    }
    return board;
}

WallBits random_wall_bits(int total_cells, double wall_prob, int max_walls, XorShift64& rng) {
    WallBits wall_bits = 0;

    if (max_walls < 0) {
        for (int i = 0; i < total_cells; ++i) {
            if (rng.next_double() < wall_prob) {
                wall_bits |= bit_for(i);
            }
        }
        return wall_bits;
    }

    vector<int> idx(total_cells);
    iota(idx.begin(), idx.end(), 0);
    for (int i = total_cells - 1; i > 0; --i) {
        int j = rng.next_int(i + 1);
        swap(idx[i], idx[j]);
    }

    int desired = 0;
    for (int i = 0; i < total_cells; ++i) {
        if (rng.next_double() < wall_prob) ++desired;
    }
    desired = min(desired, max_walls);

    for (int i = 0; i < desired; ++i) {
        wall_bits |= bit_for(idx[i]);
    }
    return wall_bits;
}

WallBits board_to_wall_bits(int W, int H, const vector<string>& board) {
    if (static_cast<int>(board.size()) != H) {
        throw runtime_error("Board height does not match the provided dimensions.");
    }

    WallBits wall_bits = 0;
    for (int r = 0; r < H; ++r) {
        if (static_cast<int>(board[r].size()) != W) {
            throw runtime_error("Board width does not match the provided dimensions.");
        }
        for (int c = 0; c < W; ++c) {
            const char ch = board[r][c];
            if (ch == '#') {
                wall_bits |= bit_for(r * W + c);
            } else if (ch != '.') {
                throw runtime_error("Board rows may only contain '.' and '#'.");
            }
        }
    }
    return wall_bits;
}

ScoreResult score_wall_bits(int W, int H, WallBits wall_bits) {
    Solver solver(wall_bits_to_board(W, H, wall_bits));
    return solver.score();
}

ScoreResult score_wall_bits(int W, int H, WallBits wall_bits, int players) {
    Solver solver(wall_bits_to_board(W, H, wall_bits), players);
    return solver.score();
}

SolveResult solve_wall_bits(int W, int H, WallBits wall_bits, int players) {
    Solver solver(wall_bits_to_board(W, H, wall_bits), players);
    return solver.solve();
}

struct ToggleCandidate {
    WallBits mask = 0;
    uint8_t changes = 0;
};

vector<ToggleCandidate> build_toggle_candidates(int total_cells, int max_changes) {
    vector<ToggleCandidate> candidates;
    for (int changes = 1; changes <= max_changes; ++changes) {
        vector<int> idx(changes);
        iota(idx.begin(), idx.end(), 0);

        while (true) {
            WallBits mask = 0;
            for (int bit : idx) {
                mask |= bit_for(bit);
            }
            candidates.push_back({mask, static_cast<uint8_t>(changes)});

            int pos = changes - 1;
            while (pos >= 0 && idx[pos] == total_cells - changes + pos) {
                --pos;
            }
            if (pos < 0) break;

            ++idx[pos];
            for (int j = pos + 1; j < changes; ++j) {
                idx[j] = idx[j - 1] + 1;
            }
        }
    }
    return candidates;
}

bool better(const ScoreResult& a, const ScoreResult& b) {
    if (a.three_plus_options_within_diameter != b.three_plus_options_within_diameter) {
        return a.three_plus_options_within_diameter > b.three_plus_options_within_diameter;
    }
    if (a.four_options_within_diameter != b.four_options_within_diameter) {
        return a.four_options_within_diameter > b.four_options_within_diameter;
    }
    if (a.diameter != b.diameter) {
        return a.diameter > b.diameter;
    }
    if (a.num_states != b.num_states) {
        return a.num_states > b.num_states;
    }
    return a.num_open_cells > b.num_open_cells;
}

bool same_score(const ScoreResult& a, const ScoreResult& b) {
    return !better(a, b) && !better(b, a);
}

struct HillClimbResult {
    SolveResult best;
    uint64_t seed = 0;
    int width = 0;
    int height = 0;
    int players = 2;
    double wall_prob = 0.0;
    int max_walls = -1;
    int max_changes = 1;
    int max_threads = -1;
    int threads_used = 1;
    int evaluations = 0;
    int unique_evaluations = 0;
    int cache_hits = 0;
    int iterations = 0;
    int neighborhoods_examined = 0;
};

HillClimbResult run_single_hill_climb_with_initial_bits(
    int W,
    int H,
    int players,
    double wall_prob,
    uint64_t seed,
    WallBits initial_wall_bits,
    int max_walls,
    int max_changes,
    int max_threads = -1
) {
    if (W < 1 || H < 1) throw runtime_error("Width and height must be at least 1.");
    if (players < 1) throw runtime_error("players must be at least 1.");
    const int total_cells = W * H;
    if (total_cells > MAX_BITBOARD_CELLS) {
        throw runtime_error("Optimized hill-climber supports boards up to 64 cells.");
    }
    if (players > total_cells) {
        throw runtime_error("players must be between 1 and W*H.");
    }
    if (max_walls < -1 || max_walls > total_cells) {
        throw runtime_error("max_walls must be -1 or between 0 and W*H.");
    }
    if (max_changes < 1 || max_changes > total_cells) {
        throw runtime_error("max_changes must be between 1 and W*H.");
    }
    if (max_threads == 0 || max_threads < -1) {
        throw runtime_error("max_threads must be -1 or at least 1.");
    }
    if (max_walls >= 0 && count_walls(initial_wall_bits) > max_walls) {
        throw runtime_error("Initial board exceeds max_walls.");
    }

    static constexpr size_t CACHE_SHARDS = 64;
    array<unordered_map<WallBits, ScoreResult>, CACHE_SHARDS> cache_shards;
    array<mutex, CACHE_SHARDS> cache_mutexes;
    for (auto& shard : cache_shards) {
        shard.reserve(100000 / CACHE_SHARDS + 1);
    }

    atomic<int> total_evaluations = 0;
    atomic<int> unique_evaluations = 0;
    atomic<int> cache_hits = 0;

    auto get_eval = [&](WallBits wall_bits) -> ScoreResult {
        total_evaluations.fetch_add(1, memory_order_relaxed);

        const size_t shard_idx = wall_bits & (CACHE_SHARDS - 1);
        {
            lock_guard<mutex> lock(cache_mutexes[shard_idx]);
            auto it = cache_shards[shard_idx].find(wall_bits);
            if (it != cache_shards[shard_idx].end()) {
                cache_hits.fetch_add(1, memory_order_relaxed);
                return it->second;
            }
        }

        ScoreResult e = score_wall_bits(W, H, wall_bits, players);

        lock_guard<mutex> lock(cache_mutexes[shard_idx]);
        auto [it, inserted] = cache_shards[shard_idx].emplace(wall_bits, e);
        if (inserted) {
            unique_evaluations.fetch_add(1, memory_order_relaxed);
            return e;
        }
        cache_hits.fetch_add(1, memory_order_relaxed);
        return it->second;
    };

    const vector<ToggleCandidate> toggle_candidates = build_toggle_candidates(total_cells, max_changes);
    const unsigned hw_threads = max(1u, thread::hardware_concurrency());
    const size_t requested_threads = (max_threads == -1) ? hw_threads : static_cast<size_t>(max_threads);
    const size_t thread_count = min<size_t>(max<size_t>(1, requested_threads), toggle_candidates.size());

    WallBits current = initial_wall_bits;
    int current_wall_count = count_walls(current);
    ScoreResult current_eval = get_eval(current);

    int total_iterations = 0;
    int total_neighborhoods_examined = 0;

    struct NeighborhoodBest {
        bool found = false;
        size_t index = 0;
        WallBits mask = 0;
        int wall_count = 0;
        ScoreResult score;
    };

    while (true) {
        ++total_neighborhoods_examined;

        vector<NeighborhoodBest> local_bests(thread_count);
        vector<thread> workers;
        workers.reserve(thread_count > 0 ? thread_count - 1 : 0);

        auto scan_range = [&](size_t begin, size_t end, NeighborhoodBest& out) {
            for (size_t idx = begin; idx < end; ++idx) {
                const ToggleCandidate cand = toggle_candidates[idx];
                const int removed_walls = count_walls(current & cand.mask);
                const int new_wall_count = current_wall_count + int(cand.changes) - 2 * removed_walls;
                if (max_walls >= 0 && new_wall_count > max_walls) continue;

                const WallBits candidate = current ^ cand.mask;
                ScoreResult cand_eval = get_eval(candidate);
                if (!better(cand_eval, current_eval)) continue;

                if (!out.found ||
                    better(cand_eval, out.score) ||
                    (same_score(cand_eval, out.score) && idx < out.index)) {
                    out.found = true;
                    out.index = idx;
                    out.mask = cand.mask;
                    out.wall_count = new_wall_count;
                    out.score = cand_eval;
                }
            }
        };

        const size_t block_size = (toggle_candidates.size() + thread_count - 1) / thread_count;
        for (size_t t = 0; t < thread_count; ++t) {
            const size_t begin = t * block_size;
            const size_t end = min(toggle_candidates.size(), begin + block_size);
            if (begin >= end) break;
            if (t + 1 == thread_count) {
                scan_range(begin, end, local_bests[t]);
            } else {
                workers.emplace_back(scan_range, begin, end, ref(local_bests[t]));
            }
        }
        for (thread& worker : workers) {
            worker.join();
        }

        NeighborhoodBest best_move;
        for (const NeighborhoodBest& local_best : local_bests) {
            if (!local_best.found) continue;
            if (!best_move.found ||
                better(local_best.score, best_move.score) ||
                (same_score(local_best.score, best_move.score) && local_best.index < best_move.index)) {
                best_move = local_best;
            }
        }

        if (!best_move.found) break;

        current ^= best_move.mask;
        current_wall_count = best_move.wall_count;
        current_eval = best_move.score;
        ++total_iterations;
    }

    HillClimbResult out;
    out.best = solve_wall_bits(W, H, current, players);
    out.seed = seed;
    out.width = W;
    out.height = H;
    out.players = players;
    out.wall_prob = wall_prob;
    out.max_walls = max_walls;
    out.max_changes = max_changes;
    out.max_threads = max_threads;
    out.threads_used = static_cast<int>(thread_count);
    out.evaluations = total_evaluations.load(memory_order_relaxed);
    out.unique_evaluations = unique_evaluations.load(memory_order_relaxed);
    out.cache_hits = cache_hits.load(memory_order_relaxed);
    out.iterations = total_iterations;
    out.neighborhoods_examined = total_neighborhoods_examined;
    return out;
}

HillClimbResult run_single_hill_climb(
    int W,
    int H,
    int players,
    double wall_prob,
    uint64_t seed,
    int max_walls,
    int max_changes,
    int max_threads = -1
) {
    const int total_cells = W * H;
    XorShift64 rng(seed);
    const WallBits initial_wall_bits = random_wall_bits(total_cells, wall_prob, max_walls, rng);
    return run_single_hill_climb_with_initial_bits(
        W,
        H,
        players,
        wall_prob,
        seed,
        initial_wall_bits,
        max_walls,
        max_changes,
        max_threads
    );
}

HillClimbResult run_single_hill_climb_from_board(
    const vector<string>& board,
    int players,
    int max_walls,
    int max_changes,
    int max_threads = -1
) {
    if (board.empty()) {
        throw runtime_error("Board input is empty.");
    }

    const int H = static_cast<int>(board.size());
    const int W = static_cast<int>(board.front().size());
    const WallBits initial_wall_bits = board_to_wall_bits(W, H, board);
    return run_single_hill_climb_with_initial_bits(
        W,
        H,
        players,
        0.0,
        0,
        initial_wall_bits,
        max_walls,
        max_changes,
        max_threads
    );
}

string path_string(const SolveResult& res) {
    string path;
    path.reserve(res.move_sequence.size());
    for (char ch : res.move_sequence) path.push_back(ch);
    return path;
}

vector<Coord> state_coords(const SolveResult& res, StateMask mask) {
    return coords_from_state_mask(res.cells, mask);
}

void print_coord_list(ostream& os, const vector<Coord>& coords) {
    os << '[';
    for (size_t i = 0; i < coords.size(); ++i) {
        if (i) os << ", ";
        os << '(' << coords[i].r << ',' << coords[i].c << ')';
    }
    os << ']';
}

void print_coord_list_json(ostream& os, const vector<Coord>& coords) {
    os << '[';
    for (size_t i = 0; i < coords.size(); ++i) {
        if (i) os << ", ";
        os << '[' << coords[i].r << ", " << coords[i].c << ']';
    }
    os << ']';
}

void print_result(const HillClimbResult& evo) {
    const SolveResult& res = evo.best;
    if (!res.ok) {
        cout << "Diameter: null\n";
        cout << "Open cells: " << res.num_open_cells << "\n";
        cout << "States: " << res.num_states << "\n";
        cout << "Players: " << evo.players << "\n";
        cout << "Three-plus options within diameter: 0\n";
        cout << "Four options within diameter: 0\n";
        cout << "Max walls: " << evo.max_walls << "\n";
        cout << "Max changes per hill-climb step: " << evo.max_changes << "\n";
        cout << "Max threads: " << evo.max_threads << "\n";
        cout << "Threads used: " << evo.threads_used << "\n";
        cout << "Options along diameter:\n";
        cout << "No valid states for " << evo.players << " players.\n";
        cout << "Hill-climb accepted moves: " << evo.iterations << "\n";
        cout << "Neighborhoods examined: " << evo.neighborhoods_examined << "\n";
        cout << "Evaluations: " << evo.evaluations
             << " (unique: " << evo.unique_evaluations
             << ", cache hits: " << evo.cache_hits << ")\n";
        return;
    }

    const auto start_coords = state_coords(res, res.best_start_mask);
    const auto end_coords = state_coords(res, res.best_end_mask);
    auto rendered = render_solution(res);

    cout << "Three-plus options within diameter: " << res.three_plus_options_within_diameter << "\n";
    cout << "Four options within diameter: " << res.four_options_within_diameter << "\n";
    cout << "Diameter: " << res.diameter << "\n";
    cout << "Open cells: " << res.num_open_cells << "\n";
    cout << "States: " << res.num_states << "\n";
    cout << "Players: " << evo.players << "\n";
    cout << "Max walls: " << evo.max_walls << "\n";
    cout << "Max changes per hill-climb step: " << evo.max_changes << "\n";
    cout << "Max threads: " << evo.max_threads << "\n";
    cout << "Threads used: " << evo.threads_used << "\n";
    cout << "Start: ";
    print_coord_list(cout, start_coords);
    cout << "\n";
    cout << "End:   ";
    print_coord_list(cout, end_coords);
    cout << "\n";
    cout << "One shortest diameter path (" << res.move_sequence.size() << " moves): " << path_string(res) << "\n";
    cout << "Options along diameter:";
    for (int x : res.options_along_diameter) cout << ' ' << x;
    cout << "\n";
    cout << "Annotated board (# wall, . ice, a start, e end, b both):\n";
    for (const auto& row : rendered) cout << row << '\n';
    cout << "Seed: " << evo.seed << "\n";
    cout << "Hill-climb accepted moves: " << evo.iterations << "\n";
    cout << "Neighborhoods examined: " << evo.neighborhoods_examined << "\n";
    cout << "Evaluations: " << evo.evaluations
         << " (unique: " << evo.unique_evaluations
         << ", cache hits: " << evo.cache_hits << ")\n";
}

void print_result_json(const HillClimbResult& evo) {
    const SolveResult& res = evo.best;
    cout << "{\n";
    cout << "  \"seed\": " << evo.seed << ",\n";
    cout << "  \"width\": " << evo.width << ",\n";
    cout << "  \"height\": " << evo.height << ",\n";
    cout << "  \"players\": " << evo.players << ",\n";
    cout << "  \"wall_probability\": " << fixed << setprecision(6) << evo.wall_prob << ",\n";
    cout << "  \"max_walls\": " << evo.max_walls << ",\n";
    cout << "  \"max_changes\": " << evo.max_changes << ",\n";
    cout << "  \"max_threads\": " << evo.max_threads << ",\n";
    cout << "  \"threads_used\": " << evo.threads_used << ",\n";
    cout << "  \"evaluations\": " << evo.evaluations << ",\n";
    cout << "  \"unique_evaluations\": " << evo.unique_evaluations << ",\n";
    cout << "  \"cache_hits\": " << evo.cache_hits << ",\n";
    cout << "  \"iterations\": " << evo.iterations << ",\n";
    cout << "  \"neighborhoods_examined\": " << evo.neighborhoods_examined << ",\n";
    cout.unsetf(std::ios::floatfield);

    if (!res.ok) {
        cout << "  \"three_plus_options_within_diameter\": 0,\n";
        cout << "  \"four_options_within_diameter\": 0,\n";
        cout << "  \"options_along_diameter\": [],\n";
        cout << "  \"diameter\": null,\n";
        cout << "  \"open_cells\": " << res.num_open_cells << ",\n";
        cout << "  \"states\": " << res.num_states << ",\n";
        cout << "  \"start\": null,\n";
        cout << "  \"end\": null,\n";
        cout << "  \"path\": \"\",\n";
        cout << "  \"annotated_board\": [\n";
        for (size_t i = 0; i < res.board_lines.size(); ++i) {
            cout << "    \"" << json_escape(res.board_lines[i]) << "\""
                 << (i + 1 == res.board_lines.size() ? "\n" : ",\n");
        }
        cout << "  ],\n";
        cout << "  \"annotated_board_text\": \"";
        for (size_t i = 0; i < res.board_lines.size(); ++i) {
            if (i) cout << "\\n";
            cout << json_escape(res.board_lines[i]);
        }
        cout << "\"\n";
        cout << "}\n";
        return;
    }

    const auto start_coords = state_coords(res, res.best_start_mask);
    const auto end_coords = state_coords(res, res.best_end_mask);
    string path = path_string(res);
    auto rendered = render_solution(res);

    cout << "  \"three_plus_options_within_diameter\": " << res.three_plus_options_within_diameter << ",\n";
    cout << "  \"four_options_within_diameter\": " << res.four_options_within_diameter << ",\n";
    cout << "  \"options_along_diameter\": [";
    for (size_t i = 0; i < res.options_along_diameter.size(); ++i) {
        if (i) cout << ", ";
        cout << res.options_along_diameter[i];
    }
    cout << "],\n";
    cout << "  \"diameter\": " << res.diameter << ",\n";
    cout << "  \"open_cells\": " << res.num_open_cells << ",\n";
    cout << "  \"states\": " << res.num_states << ",\n";
    cout << "  \"start\": ";
    print_coord_list_json(cout, start_coords);
    cout << ",\n";
    cout << "  \"end\": ";
    print_coord_list_json(cout, end_coords);
    cout << ",\n";
    cout << "  \"path\": \"" << json_escape(path) << "\",\n";
    cout << "  \"annotated_board\": [\n";
    for (size_t i = 0; i < rendered.size(); ++i) {
        cout << "    \"" << json_escape(rendered[i]) << "\""
             << (i + 1 == rendered.size() ? "\n" : ",\n");
    }
    cout << "  ],\n";
    cout << "  \"annotated_board_text\": \"";
    for (size_t i = 0; i < rendered.size(); ++i) {
        if (i) cout << "\\n";
        cout << json_escape(rendered[i]);
    }
    cout << "\"\n";
    cout << "}\n";
}

void usage(const char* argv0) {
    cerr << "Usage:\n"
         << "  " << argv0 << " run W H wall_prob seed max_walls max_changes [max_threads] [players]\n"
         << "  " << argv0 << " run_json W H wall_prob seed max_walls max_changes [max_threads] [players]\n"
         << "  " << argv0 << " run_board_json max_changes [max_threads] [players] [max_walls]\n";
}

vector<string> read_board_lines_from_stdin() {
    vector<string> board;
    string line;
    while (getline(cin, line)) {
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        if (line.empty()) {
            throw runtime_error("Board input contains an empty row.");
        }
        board.push_back(line);
    }
    if (board.empty()) {
        throw runtime_error("Board input is empty.");
    }
    return board;
}

}  // namespace ice_evo

int main(int argc, char** argv) {
    using namespace ice_evo;
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    try {
        if (argc >= 8 && string(argv[1]) == "run") {
            int W = stoi(argv[2]);
            int H = stoi(argv[3]);
            double wall_prob = stod(argv[4]);
            uint64_t seed = std::stoull(argv[5]);
            int max_walls = stoi(argv[6]);
            int max_changes = stoi(argv[7]);
            int max_threads = (argc >= 9) ? stoi(argv[8]) : -1;
            int players = (argc >= 10) ? stoi(argv[9]) : 2;

            HillClimbResult evo = run_single_hill_climb(
                W, H, players, wall_prob, seed, max_walls, max_changes, max_threads
            );
            print_result(evo);
            return 0;
        }

        if (argc >= 8 && string(argv[1]) == "run_json") {
            int W = stoi(argv[2]);
            int H = stoi(argv[3]);
            double wall_prob = stod(argv[4]);
            uint64_t seed = std::stoull(argv[5]);
            int max_walls = stoi(argv[6]);
            int max_changes = stoi(argv[7]);
            int max_threads = (argc >= 9) ? stoi(argv[8]) : -1;
            int players = (argc >= 10) ? stoi(argv[9]) : 2;

            HillClimbResult evo = run_single_hill_climb(
                W, H, players, wall_prob, seed, max_walls, max_changes, max_threads
            );
            print_result_json(evo);
            return 0;
        }

        if (argc >= 3 && string(argv[1]) == "run_board_json") {
            int max_changes = stoi(argv[2]);
            int max_threads = (argc >= 4) ? stoi(argv[3]) : -1;
            int players = (argc >= 5) ? stoi(argv[4]) : 2;
            int max_walls = (argc >= 6) ? stoi(argv[5]) : -1;

            vector<string> board = read_board_lines_from_stdin();
            HillClimbResult evo = run_single_hill_climb_from_board(
                board,
                players,
                max_walls,
                max_changes,
                max_threads
            );
            print_result_json(evo);
            return 0;
        }

        usage(argv[0]);
        return 1;
    } catch (const exception& e) {
        cerr << "Error: " << e.what() << '\n';
        return 2;
    }
}
