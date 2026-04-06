#include <algorithm>
#include <array>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

using namespace std;

namespace ice_evo {

enum Dir : uint8_t { UP = 0, DOWN = 1, LEFT = 2, RIGHT = 3 };
static constexpr char DIR_CHAR[4] = {'U', 'D', 'L', 'R'};

struct Coord {
    int r = 0;
    int c = 0;
};

struct SolveResult {
    bool ok = false;
    int width = 0;
    int height = 0;
    int diameter = -1;
    int num_open_cells = 0;
    int num_states = 0;
    int best_start_state = -1;
    int best_end_state = -1;
    vector<Coord> cells;
    vector<int> state_a;
    vector<int> state_b;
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
    vector<string> board;
    vector<vector<int>> id_at;
    vector<Coord> cells;
    vector<int> left_stop, right_stop, up_stop, down_stop;
    vector<int> row_seg_left, row_seg_right, col_seg_up, col_seg_down;
    vector<int> state_a, state_b;
    vector<array<int, 4>> next2;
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

    explicit Solver(vector<string> lines)
        : H((int)lines.size()), W(lines.empty() ? 0 : (int)lines[0].size()), board(std::move(lines)) {
        validate_board();
        build_board_data();
        if (num_open >= 2) build_state_space();
    }

    static bool is_wall_char(char ch) { return ch == '#'; }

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
                }
            }
        }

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
                }
            }
        }
    }

    inline int state_index(int a, int b) const {
        if (a > b) std::swap(a, b);
        const int64_t aa = a;
        return int(aa * (2LL * num_open - aa - 1) / 2 + (b - a - 1));
    }

    void build_state_space() {
        num_states = num_open * (num_open - 1) / 2;
        state_a.resize(num_states);
        state_b.resize(num_states);
        next2.assign(num_states, {0, 0, 0, 0});
        seen.assign(num_states, 0);
        dist.assign(num_states, 0);
        parent.assign(num_states, -1);
        parent_move.assign(num_states, 255);
        queue_arr.assign(num_states, 0);

        int s = 0;
        for (int a = 0; a < num_open; ++a) {
            for (int b = a + 1; b < num_open; ++b) {
                state_a[s] = a;
                state_b[s] = b;
                ++s;
            }
        }

        for (int st = 0; st < num_states; ++st) {
            const int a = state_a[st];
            const int b = state_b[st];
            const Coord p = cells[a];
            const Coord q = cells[b];

            if (p.c == q.c && col_seg_up[a] == col_seg_up[b] && col_seg_down[a] == col_seg_down[b]) {
                const int c = p.c;
                const int u = col_seg_up[a];
                const int na = cell_id(u, c);
                const int nb = cell_id(u + 1, c);
                next2[st][UP] = state_index(na, nb);
            } else {
                next2[st][UP] = state_index(up_stop[a], up_stop[b]);
            }

            if (p.c == q.c && col_seg_up[a] == col_seg_up[b] && col_seg_down[a] == col_seg_down[b]) {
                const int c = p.c;
                const int d = col_seg_down[a];
                const int na = cell_id(d - 1, c);
                const int nb = cell_id(d, c);
                next2[st][DOWN] = state_index(na, nb);
            } else {
                next2[st][DOWN] = state_index(down_stop[a], down_stop[b]);
            }

            if (p.r == q.r && row_seg_left[a] == row_seg_left[b] && row_seg_right[a] == row_seg_right[b]) {
                const int r = p.r;
                const int l = row_seg_left[a];
                const int na = cell_id(r, l);
                const int nb = cell_id(r, l + 1);
                next2[st][LEFT] = state_index(na, nb);
            } else {
                next2[st][LEFT] = state_index(left_stop[a], left_stop[b]);
            }

            if (p.r == q.r && row_seg_left[a] == row_seg_left[b] && row_seg_right[a] == row_seg_right[b]) {
                const int r = p.r;
                const int rr = row_seg_right[a];
                const int na = cell_id(r, rr - 1);
                const int nb = cell_id(r, rr);
                next2[st][RIGHT] = state_index(na, nb);
            } else {
                next2[st][RIGHT] = state_index(right_stop[a], right_stop[b]);
            }
        }
    }

    SearchTrace compute_search_trace() {
        SearchTrace out;
        if (num_open < 2 || num_states == 0) return out;

        int best_d = -1;
        int best_s = -1;
        int best_t = -1;

        uint32_t gen = 1;
        for (int src = 0; src < num_states; ++src, ++gen) {
            if (gen == 0) {
                fill(seen.begin(), seen.end(), 0);
                gen = 1;
            }
            int head = 0, tail = 0;
            seen[src] = gen;
            dist[src] = 0;
            queue_arr[tail++] = src;

            while (head < tail) {
                const int u = queue_arr[head++];
                const uint32_t du = dist[u];
                if ((int)du > best_d) {
                    best_d = (int)du;
                    best_s = src;
                    best_t = u;
                }
                const auto& nxt = next2[u];
                int v = nxt[0];
                if (seen[v] != gen) { seen[v] = gen; dist[v] = du + 1; queue_arr[tail++] = v; }
                v = nxt[1];
                if (seen[v] != gen) { seen[v] = gen; dist[v] = du + 1; queue_arr[tail++] = v; }
                v = nxt[2];
                if (seen[v] != gen) { seen[v] = gen; dist[v] = du + 1; queue_arr[tail++] = v; }
                v = nxt[3];
                if (seen[v] != gen) { seen[v] = gen; dist[v] = du + 1; queue_arr[tail++] = v; }
            }
        }

        fill(dist.begin(), dist.end(), numeric_limits<uint32_t>::max());
        fill(parent.begin(), parent.end(), -1);
        fill(parent_move.begin(), parent_move.end(), 255);
        int head = 0, tail = 0;
        dist[best_s] = 0;
        queue_arr[tail++] = best_s;
        while (head < tail) {
            const int u = queue_arr[head++];
            if (u == best_t) break;
            const uint32_t du = dist[u];
            const auto& nxt = next2[u];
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
            const auto& nxt = next2[cur];
            int valid_nontrivial = 0;
            valid_nontrivial += (nxt[0] != cur);
            valid_nontrivial += (nxt[1] != cur);
            valid_nontrivial += (nxt[2] != cur);
            valid_nontrivial += (nxt[3] != cur);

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
        if (num_open < 2 || num_states == 0) return out;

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
        out.board_lines = board;
        out.num_open_cells = num_open;
        out.num_states = num_states;
        if (num_open < 2 || num_states == 0) return out;

        SearchTrace trace = compute_search_trace();
        out.ok = trace.ok;
        out.diameter = trace.diameter;
        out.best_start_state = trace.best_start_state;
        out.best_end_state = trace.best_end_state;
        out.cells = cells;
        out.state_a = state_a;
        out.state_b = state_b;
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

    auto mark = [&](int state, char ch) {
        const int a = r.state_a[state];
        const int b = r.state_b[state];
        const Coord p = r.cells[a];
        const Coord q = r.cells[b];
        for (Coord z : {p, q}) {
            if (ch == 'e') {
                g[z.r][z.c] = 'e';
            } else if (ch == 'a') {
                g[z.r][z.c] = (g[z.r][z.c] == 'e') ? 'b' : 'a';
            }
        }
    };

    mark(r.best_end_state, 'e');
    mark(r.best_start_state, 'a');
    return g;
}

}  // namespace ice_evo
