#include <cstdint>
#include <iomanip>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

using namespace std;

#include "ice_maze_solver.cpp"

namespace ice_evo {

using WallBits = uint64_t;
static constexpr int MAX_BITBOARD_CELLS = 64;

inline WallBits bit_for(int idx) {
    return WallBits{1} << idx;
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

ScoreResult score_wall_bits(int W, int H, WallBits wall_bits, int players) {
    Solver solver(wall_bits_to_board(W, H, wall_bits), players);
    return solver.score();
}

int difficulty_from_score(const ScoreResult& score) {
    if (!score.ok) {
        return 0;
    }
    return score.three_plus_options_within_diameter;
}

void validate_inputs(int W, int H, int players, int bit_changes) {
    if (W < 1 || H < 1) {
        throw runtime_error("Width and height must be at least 1.");
    }

    const int total_cells = W * H;
    if (total_cells > MAX_BITBOARD_CELLS) {
        throw runtime_error("Boards larger than 64 cells cannot be encoded into a game_id.");
    }
    if (players < 1 || players > total_cells) {
        throw runtime_error("players must be between 1 and W*H.");
    }
    if (bit_changes < 0 || bit_changes > total_cells) {
        throw runtime_error("bit_changes must be between 0 and W*H.");
    }
}

void validate_wall_bits(int W, int H, WallBits wall_bits) {
    const int total_cells = W * H;
    if (total_cells < MAX_BITBOARD_CELLS && (wall_bits >> total_cells) != 0) {
        throw runtime_error("game_id uses bits outside the board dimensions.");
    }
}

void emit_score_json(int W, int H, WallBits wall_bits, int players) {
    const ScoreResult score = score_wall_bits(W, H, wall_bits, players);
    cout << "{\n";
    cout << "  \"game_id\": " << wall_bits << ",\n";
    cout << "  \"difficulty\": " << difficulty_from_score(score) << ",\n";
    cout << "  \"diameter\": " << score.diameter << ",\n";
    cout << "  \"open_cells\": " << score.num_open_cells << ",\n";
    cout << "  \"states\": " << score.num_states << ",\n";
    cout << "  \"three_plus_options_within_diameter\": "
         << score.three_plus_options_within_diameter << ",\n";
    cout << "  \"four_options_within_diameter\": "
         << score.four_options_within_diameter << "\n";
    cout << "}\n";
}

template <typename Func>
void for_each_toggle_mask(int total_cells, int bit_changes, Func&& func) {
    if (bit_changes == 0) {
        func(WallBits{0});
        return;
    }

    vector<int> idx(bit_changes);
    for (int i = 0; i < bit_changes; ++i) {
        idx[i] = i;
    }

    while (true) {
        WallBits mask = 0;
        for (int bit : idx) {
            mask |= bit_for(bit);
        }
        func(mask);

        int pos = bit_changes - 1;
        while (pos >= 0 && idx[pos] == total_cells - bit_changes + pos) {
            --pos;
        }
        if (pos < 0) {
            break;
        }

        ++idx[pos];
        for (int next = pos + 1; next < bit_changes; ++next) {
            idx[next] = idx[next - 1] + 1;
        }
    }
}

void emit_neighborhood_json(int W, int H, WallBits wall_bits, int players, int bit_changes) {
    const int total_cells = W * H;
    const ScoreResult original_score = score_wall_bits(W, H, wall_bits, players);

    cout << "{\n";
    cout << "  \"game_id\": " << wall_bits << ",\n";
    cout << "  \"difficulty\": " << difficulty_from_score(original_score) << ",\n";
    cout << "  \"bit_changes\": " << bit_changes << ",\n";
    cout << "  \"neighborhood\": {\n";

    bool first = true;
    for_each_toggle_mask(total_cells, bit_changes, [&](WallBits toggle_mask) {
        const WallBits mutated = wall_bits ^ toggle_mask;
        const ScoreResult mutated_score = score_wall_bits(W, H, mutated, players);
        if (!first) {
            cout << ",\n";
        }
        first = false;
        cout << "    \"" << mutated << "\": " << difficulty_from_score(mutated_score);
    });

    cout << "\n";
    cout << "  }\n";
    cout << "}\n";
}

uint64_t combination_count(int n, int k) {
    if (k < 0 || k > n) {
        return 0;
    }
    k = min(k, n - k);
    __int128 value = 1;
    for (int i = 1; i <= k; ++i) {
        value = (value * (n - k + i)) / i;
    }
    return static_cast<uint64_t>(value);
}

void print_progress_bar(uint64_t processed, uint64_t total) {
    static constexpr int BAR_WIDTH = 32;
    const double fraction = total == 0 ? 1.0 : static_cast<double>(processed) / static_cast<double>(total);
    const int filled = static_cast<int>(fraction * BAR_WIDTH);

    cerr << '\r' << '[';
    for (int i = 0; i < BAR_WIDTH; ++i) {
        cerr << (i < filled ? '=' : ' ');
    }
    cerr << "] "
         << setw(6) << fixed << setprecision(2) << (fraction * 100.0) << "% "
         << '(' << processed << '/' << total << ')';
    cerr.flush();
}

void emit_combo_buckets_json(int W, int H, int wall_count, int min_difficulty, int players) {
    if (min_difficulty < 0) {
        throw runtime_error("min_difficulty must be non-negative.");
    }

    const int total_cells = W * H;
    const uint64_t total_combos = combination_count(total_cells, wall_count);
    map<int, vector<WallBits>, greater<int>> buckets;
    uint64_t processed = 0;

    print_progress_bar(0, total_combos);

    for_each_toggle_mask(total_cells, wall_count, [&](WallBits wall_bits) {
        const ScoreResult score = score_wall_bits(W, H, wall_bits, players);
        const int difficulty = difficulty_from_score(score);
        if (difficulty >= min_difficulty) {
            buckets[difficulty].push_back(wall_bits);
        }

        ++processed;
        if (processed == total_combos || processed % 8192 == 0) {
            print_progress_bar(processed, total_combos);
        }
    });

    cerr << '\n';

    cout << "{\n";
    bool first_bucket = true;
    for (const auto& [difficulty, game_ids] : buckets) {
        if (!first_bucket) {
            cout << ",\n";
        }
        first_bucket = false;

        cout << "  \"" << difficulty << "\": [";
        for (size_t i = 0; i < game_ids.size(); ++i) {
            if (i == 0) {
                cout << '\n';
            } else {
                cout << ",\n";
            }
            cout << "    " << game_ids[i];
        }
        if (!game_ids.empty()) {
            cout << '\n' << "  ";
        }
        cout << "]";
    }
    if (!buckets.empty()) {
        cout << '\n';
    }
    cout << "}\n";
}

void usage(const char* argv0) {
    cerr << "Usage:\n"
         << "  " << argv0 << " score_json W H game_id [players]\n"
         << "  " << argv0 << " neighborhood_json W H game_id bit_changes [players]\n"
         << "  " << argv0 << " combo_buckets_json W H wall_count min_difficulty [players]\n";
}

}  // namespace ice_evo

int main(int argc, char** argv) {
    using namespace ice_evo;
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    try {
        if (argc >= 5 && string(argv[1]) == "score_json") {
            const int W = stoi(argv[2]);
            const int H = stoi(argv[3]);
            const WallBits wall_bits = stoull(argv[4]);
            const int players = (argc >= 6) ? stoi(argv[5]) : 2;

            validate_inputs(W, H, players, 0);
            validate_wall_bits(W, H, wall_bits);
            emit_score_json(W, H, wall_bits, players);
            return 0;
        }

        if (argc >= 6 && string(argv[1]) == "neighborhood_json") {
            const int W = stoi(argv[2]);
            const int H = stoi(argv[3]);
            const WallBits wall_bits = stoull(argv[4]);
            const int bit_changes = stoi(argv[5]);
            const int players = (argc >= 7) ? stoi(argv[6]) : 2;

            validate_inputs(W, H, players, bit_changes);
            validate_wall_bits(W, H, wall_bits);
            emit_neighborhood_json(W, H, wall_bits, players, bit_changes);
            return 0;
        }

        if (argc >= 6 && string(argv[1]) == "combo_buckets_json") {
            const int W = stoi(argv[2]);
            const int H = stoi(argv[3]);
            const int wall_count = stoi(argv[4]);
            const int min_difficulty = stoi(argv[5]);
            const int players = (argc >= 7) ? stoi(argv[6]) : 2;

            validate_inputs(W, H, players, wall_count);
            emit_combo_buckets_json(W, H, wall_count, min_difficulty, players);
            return 0;
        }

        usage(argv[0]);
        return 1;
    } catch (const exception& e) {
        cerr << "Error: " << e.what() << '\n';
        return 2;
    }
}
