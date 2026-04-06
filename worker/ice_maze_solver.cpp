#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

using namespace std;

namespace ice_evo {

enum Dir : uint8_t { UP = 0, DOWN = 1, LEFT = 2, RIGHT = 3 };
static constexpr char DIR_CHAR[4] = {'U', 'D', 'L', 'R'};
static constexpr uint64_t MAX_EXACT_STATE_COUNT = 50000;

struct Coord {
    int r = 0;
    int c = 0;
};

using StateMask = uint64_t;

inline StateMask state_bit_for(int idx) {
    return StateMask{1} << idx;
}

vector<Coord> coords_from_state_mask(const vector<Coord>& cells, StateMask mask) {
    vector<Coord> coords;
    while (mask != 0) {
        const int cell_idx = std::countr_zero(mask);
        coords.push_back(cells[cell_idx]);
        mask &= (mask - 1);
    }
    return coords;
}

struct SolveResult {
    bool ok = false;
    int width = 0;
    int height = 0;
    int players = 2;
    int diameter = -1;
    int num_open_cells = 0;
    int num_states = 0;
    StateMask best_start_mask = 0;
    StateMask best_end_mask = 0;
    vector<Coord> cells;
    vector<char> move_sequence;
    vector<string> board_lines;

    vector<int> options_along_diameter;
    int three_plus_options_within_diameter = 0;
    int four_options_within_diameter = 0;
};

struct ScoreResult {
    bool ok = false;
    int diameter = -1;
    int num_open_cells = 0;
    int num_states = 0;
    int three_plus_options_within_diameter = 0;
    int four_options_within_diameter = 0;
};

struct Solver {
    int H = 0, W = 0;
    int player_count = 2;
    vector<string> board;
    vector<vector<int>> id_at;
    vector<Coord> cells;
    vector<int> left_stop, right_stop, up_stop, down_stop;
    vector<int> row_seg_left, row_seg_right, col_seg_up, col_seg_down;
    vector<int> row_segment_id, col_segment_id;
    vector<StateMask> state_masks;
    unordered_map<StateMask, int> state_index_by_mask;
    vector<array<int, 4>> next_states;
    vector<uint32_t> seen;
    vector<uint32_t> dist;
    vector<int> parent;
    vector<uint8_t> parent_move;
    vector<int> queue_arr;
    int num_open = 0;
    int num_states = 0;

    struct SearchTrace {
        bool ok = false;
        int diameter = -1;
        int best_start_state = -1;
        int best_end_state = -1;
        vector<uint8_t> move_dirs;
    };

    explicit Solver(vector<string> lines, int players = 2)
        : H((int)lines.size()),
          W(lines.empty() ? 0 : (int)lines[0].size()),
          player_count(players),
          board(std::move(lines)) {
        validate_board();
        if (player_count < 1) {
            throw runtime_error("Player count must be at least 1.");
        }
        build_board_data();
        if (num_open >= player_count) build_state_space();
    }

    static bool is_wall_char(char ch) { return ch == '#'; }

    static uint64_t binomial_capped(int n, int k, uint64_t cap) {
        if (k < 0 || k > n) return 0;
        k = min(k, n - k);
        __int128 value = 1;
        for (int i = 1; i <= k; ++i) {
            value = (value * (n - k + i)) / i;
            if (value > static_cast<__int128>(cap)) {
                return cap + 1;
            }
        }
        return static_cast<uint64_t>(value);
    }

    void validate_board() const {
        if (H == 0 || W == 0) throw runtime_error("Board must have positive dimensions.");
        for (const auto& row : board) {
            if ((int)row.size() != W) throw runtime_error("Board must be rectangular.");
        }
    }

    inline int cell_id(int r, int c) const { return id_at[r][c]; }

    void build_board_data() {
        id_at.assign(H, vector<int>(W, -1));
        cells.clear();
        num_open = 0;
        for (int r = 0; r < H; ++r) {
            for (int c = 0; c < W; ++c) {
                if (!is_wall_char(board[r][c])) {
                    id_at[r][c] = num_open++;
                    cells.push_back({r, c});
                }
            }
        }

        left_stop.assign(num_open, -1);
        right_stop.assign(num_open, -1);
        up_stop.assign(num_open, -1);
        down_stop.assign(num_open, -1);
        row_seg_left.assign(num_open, -1);
        row_seg_right.assign(num_open, -1);
        col_seg_up.assign(num_open, -1);
        col_seg_down.assign(num_open, -1);
        row_segment_id.assign(num_open, -1);
        col_segment_id.assign(num_open, -1);

        int next_row_segment = 0;
        for (int r = 0; r < H; ++r) {
            int c = 0;
            while (c < W) {
                while (c < W && is_wall_char(board[r][c])) ++c;
                if (c >= W) break;
                int l = c;
                while (c < W && !is_wall_char(board[r][c])) ++c;
                int rr = c - 1;
                int left_id = cell_id(r, l);
                int right_id = cell_id(r, rr);
                for (int x = l; x <= rr; ++x) {
                    int id = cell_id(r, x);
                    left_stop[id] = left_id;
                    right_stop[id] = right_id;
                    row_seg_left[id] = l;
                    row_seg_right[id] = rr;
                    row_segment_id[id] = next_row_segment;
                }
                ++next_row_segment;
            }
        }

        int next_col_segment = 0;
        for (int c = 0; c < W; ++c) {
            int r = 0;
            while (r < H) {
                while (r < H && is_wall_char(board[r][c])) ++r;
                if (r >= H) break;
                int u = r;
                while (r < H && !is_wall_char(board[r][c])) ++r;
                int d = r - 1;
                int up_id = cell_id(u, c);
                int down_id = cell_id(d, c);
                for (int y = u; y <= d; ++y) {
                    int id = cell_id(y, c);
                    up_stop[id] = up_id;
                    down_stop[id] = down_id;
                    col_seg_up[id] = u;
                    col_seg_down[id] = d;
                    col_segment_id[id] = next_col_segment;
                }
                ++next_col_segment;
            }
        }
    }

    void generate_state_masks(int next_cell, int remaining, StateMask mask) {
        if (remaining == 0) {
            state_index_by_mask.emplace(mask, static_cast<int>(state_masks.size()));
            state_masks.push_back(mask);
            return;
        }

        for (int cell = next_cell; cell <= num_open - remaining; ++cell) {
            generate_state_masks(cell + 1, remaining - 1, mask | state_bit_for(cell));
        }
    }

    StateMask transition_mask(StateMask state_mask, Dir dir) const {
        vector<pair<int, int>> grouped_cells;
        grouped_cells.reserve(player_count);

        while (state_mask != 0) {
            const int cell_idx = std::countr_zero(state_mask);
            const int segment =
                (dir == LEFT || dir == RIGHT) ? row_segment_id[cell_idx] : col_segment_id[cell_idx];
            grouped_cells.push_back({segment, cell_idx});
            state_mask &= (state_mask - 1);
        }

        sort(grouped_cells.begin(), grouped_cells.end());

        StateMask out = 0;
        size_t i = 0;
        while (i < grouped_cells.size()) {
            size_t j = i + 1;
            while (j < grouped_cells.size() && grouped_cells[j].first == grouped_cells[i].first) {
                ++j;
            }

            const int exemplar = grouped_cells[i].second;
            const Coord pos = cells[exemplar];
            const int group_size = static_cast<int>(j - i);

            if (dir == LEFT) {
                const int l = row_seg_left[exemplar];
                for (int offset = 0; offset < group_size; ++offset) {
                    out |= state_bit_for(cell_id(pos.r, l + offset));
                }
            } else if (dir == RIGHT) {
                const int rr = row_seg_right[exemplar];
                for (int offset = 0; offset < group_size; ++offset) {
                    out |= state_bit_for(cell_id(pos.r, rr - group_size + 1 + offset));
                }
            } else if (dir == UP) {
                const int u = col_seg_up[exemplar];
                for (int offset = 0; offset < group_size; ++offset) {
                    out |= state_bit_for(cell_id(u + offset, pos.c));
                }
            } else {
                const int d = col_seg_down[exemplar];
                for (int offset = 0; offset < group_size; ++offset) {
                    out |= state_bit_for(cell_id(d - group_size + 1 + offset, pos.c));
                }
            }

            i = j;
        }

        return out;
    }

    void build_state_space() {
        const uint64_t state_count = binomial_capped(num_open, player_count, MAX_EXACT_STATE_COUNT);
        if (state_count == 0) return;
        if (state_count > MAX_EXACT_STATE_COUNT) {
            throw runtime_error(
                "State space is too large for the exact solver. Reduce the board size, add walls, or use fewer players."
            );
        }

        state_masks.reserve(static_cast<size_t>(state_count));
        state_index_by_mask.reserve(static_cast<size_t>(state_count * 2));
        generate_state_masks(0, player_count, 0);

        num_states = static_cast<int>(state_masks.size());
        next_states.assign(num_states, {0, 0, 0, 0});
        seen.assign(num_states, 0);
        dist.assign(num_states, 0);
        parent.assign(num_states, -1);
        parent_move.assign(num_states, 255);
        queue_arr.assign(num_states, 0);

        for (int st = 0; st < num_states; ++st) {
            const StateMask mask = state_masks[st];
            for (uint8_t d = 0; d < 4; ++d) {
                const StateMask moved = transition_mask(mask, static_cast<Dir>(d));
                auto it = state_index_by_mask.find(moved);
                if (it == state_index_by_mask.end()) {
                    throw runtime_error("Internal solver error: missing next-state index.");
                }
                next_states[st][d] = it->second;
            }
        }
    }

    SearchTrace compute_search_trace() {
        SearchTrace out;
        if (num_open < player_count || num_states == 0) return out;

        int best_d = -1;
        int best_s = -1;
        int best_t = -1;

        uint32_t gen = 1;
        for (int src = 0; src < num_states; ++src, ++gen) {
            if (gen == 0) {
                fill(seen.begin(), seen.end(), 0);
                gen = 1;
            }

            int head = 0;
            int tail = 0;
            seen[src] = gen;
            dist[src] = 0;
            queue_arr[tail++] = src;

            while (head < tail) {
                const int u = queue_arr[head++];
                const uint32_t du = dist[u];
                if ((int)du > best_d) {
                    best_d = static_cast<int>(du);
                    best_s = src;
                    best_t = u;
                }

                const auto& nxt = next_states[u];
                for (uint8_t d = 0; d < 4; ++d) {
                    const int v = nxt[d];
                    if (seen[v] != gen) {
                        seen[v] = gen;
                        dist[v] = du + 1;
                        queue_arr[tail++] = v;
                    }
                }
            }
        }

        fill(dist.begin(), dist.end(), numeric_limits<uint32_t>::max());
        fill(parent.begin(), parent.end(), -1);
        fill(parent_move.begin(), parent_move.end(), 255);

        int head = 0;
        int tail = 0;
        dist[best_s] = 0;
        queue_arr[tail++] = best_s;
        while (head < tail) {
            const int u = queue_arr[head++];
            if (u == best_t) break;
            const uint32_t du = dist[u];
            const auto& nxt = next_states[u];
            for (uint8_t d = 0; d < 4; ++d) {
                const int v = nxt[d];
                if (dist[v] == numeric_limits<uint32_t>::max()) {
                    dist[v] = du + 1;
                    parent[v] = u;
                    parent_move[v] = d;
                    queue_arr[tail++] = v;
                }
            }
        }

        vector<uint8_t> rev_moves;
        for (int cur = best_t; cur != best_s; cur = parent[cur]) {
            rev_moves.push_back(parent_move[cur]);
        }
        reverse(rev_moves.begin(), rev_moves.end());

        out.ok = true;
        out.diameter = best_d;
        out.best_start_state = best_s;
        out.best_end_state = best_t;
        out.move_dirs = std::move(rev_moves);
        return out;
    }

    void compute_path_metrics(
        const SearchTrace& trace,
        int& three_plus,
        int& four,
        vector<int>* options_along_diameter
    ) const {
        three_plus = 0;
        four = 0;

        if (options_along_diameter != nullptr) {
            options_along_diameter->clear();
            options_along_diameter->reserve(trace.move_dirs.size());
        }

        int cur = trace.best_start_state;
        for (uint8_t dir : trace.move_dirs) {
            const auto& nxt = next_states[cur];
            int valid_nontrivial = 0;
            for (uint8_t d = 0; d < 4; ++d) {
                valid_nontrivial += (nxt[d] != cur);
            }

            if (options_along_diameter != nullptr) {
                options_along_diameter->push_back(valid_nontrivial);
            }
            if (valid_nontrivial >= 3) ++three_plus;
            if (valid_nontrivial == 4) ++four;

            cur = nxt[dir];
        }
    }

    ScoreResult score() {
        ScoreResult out;
        out.num_open_cells = num_open;
        out.num_states = num_states;
        if (num_open < player_count || num_states == 0) return out;

        SearchTrace trace = compute_search_trace();
        out.ok = trace.ok;
        out.diameter = trace.diameter;
        compute_path_metrics(
            trace,
            out.three_plus_options_within_diameter,
            out.four_options_within_diameter,
            nullptr
        );
        return out;
    }

    SolveResult solve() {
        SolveResult out;
        out.width = W;
        out.height = H;
        out.players = player_count;
        out.board_lines = board;
        out.num_open_cells = num_open;
        out.num_states = num_states;
        if (num_open < player_count || num_states == 0) return out;

        SearchTrace trace = compute_search_trace();
        out.ok = trace.ok;
        out.diameter = trace.diameter;
        out.best_start_mask = state_masks[trace.best_start_state];
        out.best_end_mask = state_masks[trace.best_end_state];
        out.cells = cells;
        out.move_sequence.reserve(trace.move_dirs.size());
        for (uint8_t dir : trace.move_dirs) {
            out.move_sequence.push_back(DIR_CHAR[dir]);
        }
        compute_path_metrics(
            trace,
            out.three_plus_options_within_diameter,
            out.four_options_within_diameter,
            &out.options_along_diameter
        );
        return out;
    }
};

vector<string> render_solution(const SolveResult& r) {
    vector<string> g = r.board_lines;
    if (!r.ok) return g;

    auto mark = [&](StateMask state_mask, char ch) {
        for (const Coord& z : coords_from_state_mask(r.cells, state_mask)) {
            if (ch == 'e') {
                g[z.r][z.c] = (g[z.r][z.c] == 'a') ? 'b' : 'e';
            } else if (ch == 'a') {
                g[z.r][z.c] = (g[z.r][z.c] == 'e') ? 'b' : 'a';
            }
        }
    };

    mark(r.best_end_mask, 'e');
    mark(r.best_start_mask, 'a');
    return g;
}

}  // namespace ice_evo
