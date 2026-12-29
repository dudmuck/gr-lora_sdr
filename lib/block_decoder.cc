#include "block_decoder.h"

#include <algorithm>
#include <limits>
#include <numeric>
#include <utility>

namespace gr {
    namespace lora_sdr {

        // Best values tried when one, two or three of the four symbols don't have their best value
        static const int N_BEST[3] = {8, 4, 2};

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

        std::vector<block_decoder::candidate> block_decoder::decode(const std::vector<std::vector<float>> &metrics, int cr, size_t max_blocks) const {
            const int n = 4 + cr;
            const int n_values = metrics[0].size();
            const int n_best = std::min(N_BEST[0], n_values);

            // The best values of every symbol, in descending order
            std::vector<std::array<uint32_t, 8>> best_values(n);
            std::vector<uint32_t> order(n_values);
            for (int j = 0; j < n; j++) {
                const std::vector<float> &m = metrics[j];
                std::iota(order.begin(), order.end(), 0);
                std::partial_sort(order.begin(), order.begin() + n_best, order.end(),
                                  [&m](uint32_t a, uint32_t b) { return m[a] > m[b]; });
                std::copy_n(order.begin(), n_best, best_values[j].begin());
            }

            std::vector<uint32_t> block(n);
            std::vector<candidate> best;
            best.reserve(max_blocks + 1);
            float least_metric = -std::numeric_limits<float>::infinity();  // needed to get into the list

            // Complete the block from four symbols, given by the rank of their value, and keep it if it is one of the best
            auto try_block = [&](const info_set &set, const std::array<int, 4> &rank) {
                std::array<uint32_t, 16> sums;
                sums[0] = 0;
                for (int i = 0; i < 4; i++)
                    for (int s = 0; s < (1 << i); s++)
                        sums[(1 << i) + s] = sums[s] ^ best_values[set.symb[i]][rank[i]];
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
            bool all_best = true;
            try_block(m_info_sets[cr - 1][0], {0, 0, 0, 0});
            for (int j = 0; j < n; j++)
                all_best &= best[0].values[j] == best_values[j][0];
            if (all_best)
                return best;

            for (const info_set &set : m_info_sets[cr - 1]) {
                try_block(set, {0, 0, 0, 0});
                // one, two or three of the four symbols take another value than their best
                for (int mask = 1; mask < 15; mask++) {
                    const int limit = std::min(N_BEST[__builtin_popcount(mask) - 1], n_values);
                    std::array<int, 4> rank;
                    for (int i = 0; i < 4; i++)
                        rank[i] = (mask >> i) & 1;
                    while (true) {
                        try_block(set, rank);
                        int i = 0;
                        for (; i < 4; i++) {
                            if (!(mask & (1 << i)))
                                continue;
                            if (++rank[i] < limit)
                                break;
                            rank[i] = 1;
                        }
                        if (i == 4)
                            break;
                    }
                }
            }
            return best;
        }

    } /* namespace lora_sdr */
} /* namespace gr */
