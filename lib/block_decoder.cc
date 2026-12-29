#include "block_decoder.h"

#include <algorithm>
#include <limits>
#include <utility>

namespace gr {
    namespace lora_sdr {

        // Best values tried when one, two or three of the four symbols don't have their best value
        static const int N_BEST[3] = {8, 4, 2};
        static const int N_BEST_LIST[3] = {32, 8, 4};  // for list()

        uint8_t block_decoder::generator(int cr, int j) {
            static const uint8_t parity[4] = {0b0111, 0b1110, 0b1011, 0b1101};
            if (j < 4)
                return 1 << j;
            return cr == 1 ? 0b1111 : parity[j - 4];
        }

        block_decoder::block_decoder() {
            for (int cr = 1; cr <= 4; cr++) {
                const int n = 4 + cr;
                for (int mask = 0; mask < (1 << n); mask++) {
                    if (__builtin_popcount(mask) != 4)
                        continue;
                    info_set set;
                    for (int j = 0, i = 0; j < n; j++)
                        if (mask & (1 << j))
                            set.symb[i++] = j;

                    // Express the data symbols by the chosen ones (Gauss-Jordan elimination)
                    std::array<uint8_t, 4> row, comb;
                    for (int i = 0; i < 4; i++) {
                        row[i] = generator(cr, set.symb[i]);
                        comb[i] = 1 << i;
                    }
                    bool independent = true;
                    for (int c = 0; c < 4 && independent; c++) {
                        int p = c;
                        while (p < 4 && !(row[p] & (1 << c)))
                            p++;
                        if (p == 4) {
                            independent = false;
                            break;
                        }
                        std::swap(row[c], row[p]);
                        std::swap(comb[c], comb[p]);
                        for (int i = 0; i < 4; i++)
                            if (i != c && (row[i] & (1 << c))) {
                                row[i] ^= row[c];
                                comb[i] ^= comb[c];
                            }
                    }
                    if (!independent)
                        continue;
                    set.sum.fill(0);
                    for (int j = 0; j < n; j++)
                        for (int i = 0; i < 4; i++)
                            if (generator(cr, j) & (1 << i))
                                set.sum[j] ^= comb[i];
                    m_info_sets[cr - 1].push_back(set);
                }
            }
        }

        block_decoder::candidate block_decoder::decode(const block_metrics &metrics, int cr) const {
            return std::move(search(metrics, cr, N_BEST, 1, -std::numeric_limits<float>::infinity())[0]);
        }

        std::vector<block_decoder::candidate> block_decoder::list(const block_metrics &metrics, int cr, size_t max_blocks, float least_metric) const {
            return search(metrics, cr, N_BEST_LIST, max_blocks, least_metric);
        }

        std::vector<block_decoder::candidate> block_decoder::search(const block_metrics &metrics, int cr, const int (&n_best)[3], size_t max_blocks, float least_metric) const {
            const int n = 4 + cr;
            const uint32_t n_values = metrics[0].size();

            // No block has a higher metric than the best values of all symbols together. Another value costs its
            // distance to the best one, so those too far away for least_metric are left out.
            std::array<float, 8> highest;
            float limit = 0;
            for (int j = 0; j < n; j++) {
                highest[j] = *std::max_element(metrics[j].begin(), metrics[j].end());
                limit += highest[j];
            }
            limit += 1e-3f;  // rounding
            if (limit <= least_metric)
                return {};

            // The best values of every symbol, in descending order
            struct value {
                uint32_t value;
                float loss;
            };
            std::array<std::vector<value>, 8> best_values;
            for (int j = 0; j < n; j++) {
                std::vector<value> &v = best_values[j];
                for (uint32_t i = 0; i < n_values; i++)
                    if (limit - (highest[j] - metrics[j][i]) > least_metric)
                        v.push_back({i, highest[j] - metrics[j][i]});
                const size_t size = std::min<size_t>(n_best[0], v.size());
                std::partial_sort(v.begin(), v.begin() + size, v.end(), [](const value &a, const value &b) { return a.loss < b.loss; });
                v.resize(size);
            }

            std::vector<uint32_t> block(n);
            std::vector<candidate> best;

            // Complete the block from four symbols, given by the rank of their value, and keep it if it is one of the best
            auto try_block = [&](const info_set &set, const std::array<int, 4> &rank) {
                float loss = 0;
                for (int i = 0; i < 4; i++)
                    loss += best_values[set.symb[i]][rank[i]].loss;
                if (limit - loss <= least_metric)
                    return;
                std::array<uint32_t, 16> sums;
                sums[0] = 0;
                for (int i = 0; i < 4; i++)
                    for (int s = 0; s < (1 << i); s++)
                        sums[(1 << i) + s] = sums[s] ^ best_values[set.symb[i]][rank[i]].value;
                float metric = 0;
                for (int j = 0; j < n; j++) {
                    block[j] = sums[set.sum[j]];
                    metric += metrics[j][block[j]];
                }
                if (metric <= least_metric)
                    return;
                auto place = best.begin();
                while (place != best.end() && place->metric > metric)
                    ++place;
                // The same block is found from several sets, always with the same sum
                for (auto same = place; same != best.end() && same->metric == metric; ++same)
                    if (same->values == block)
                        return;
                best.insert(place, {metric, block});
                if (best.size() > max_blocks)
                    best.pop_back();
                if (best.size() == max_blocks)
                    least_metric = best.back().metric;
            };

            // When the best values of all symbols fit together, no other block can be better
            try_block(m_info_sets[cr - 1][0], {0, 0, 0, 0});
            if (max_blocks == 1) {
                bool all_best = true;
                for (int j = 0; j < n; j++)
                    all_best &= best[0].values[j] == best_values[j][0].value;
                if (all_best)
                    return best;
            }

            for (const info_set &set : m_info_sets[cr - 1]) {
                try_block(set, {0, 0, 0, 0});
                // one, two or three of the four symbols take another value than their best
                for (int mask = 1; mask < 15; mask++) {
                    const int n_tried = n_best[__builtin_popcount(mask) - 1];
                    std::array<int, 4> rank, end;
                    bool possible = true;
                    for (int i = 0; i < 4; i++) {
                        rank[i] = (mask >> i) & 1;
                        end[i] = std::min<int>(n_tried, best_values[set.symb[i]].size());
                        possible &= rank[i] < end[i];
                    }
                    while (possible) {
                        try_block(set, rank);
                        int i = 0;
                        for (; i < 4; i++) {
                            if (!(mask & (1 << i)))
                                continue;
                            if (++rank[i] < end[i])
                                break;
                            rank[i] = 1;
                        }
                        possible = i < 4;
                    }
                }
            }
            return best;
        }

    } /* namespace lora_sdr */
} /* namespace gr */
