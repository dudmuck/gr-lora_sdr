#include "crc_correction.h"
#include "tables.h"

#include <algorithm>
#include <cmath>
#include <set>
#include <utility>

namespace gr {
    namespace lora_sdr {

        // Log-likelihood per unit of a block's metric. In theory, it is twice the amplitude of a symbol relative to the
        // noise, about 7 at the sensitivity limit. In simulations, 4 to 7 give similar results, 5 and 6 slightly better ones.
        static const float SLOPE = 5;
        static const float MIN_PROBABILITY = 0.995;     // of a new block, among all that make the CRC fit
        static const float CRC_CHANCE = 1.f / 0x10000;  // that the CRC fits by accident
        static const size_t N_CANDIDATES = 256;         // per block

        void crc_correction::write_nibbles(const std::vector<uint32_t> &values, int bits, int skip, uint8_t *out) {
            for (int c = skip; c < bits; c++) {
                uint8_t nibble = 0;
                for (int i = 0; i < 4; i++)
                    nibble |= ((values[i] >> c) & 1) << i;
                *out++ = nibble;
            }
        }

        void crc_correction::start(const std::vector<uint32_t> &first_block, int first_bits, int header_nibbles, int bits, int pay_len) {
            m_blocks.clear();
            m_metrics.clear();
            m_bits = bits;
            m_pay_len = pay_len;
            m_first_nibbles = std::max(0, first_bits - header_nibbles);
            m_nibbles.assign(m_first_nibbles, 0);
            write_nibbles(first_block, first_bits, header_nibbles, m_nibbles.data());
        }

        void crc_correction::add_block(block_decoder::candidate best, std::vector<block_decoder::block_metrics> metrics) {
            m_nibbles.resize(m_nibbles.size() + m_bits);
            write_nibbles(best.values, m_bits, 0, &m_nibbles[m_first_nibbles + m_blocks.size() * m_bits]);
            m_blocks.push_back(std::move(best));
            m_metrics.push_back(std::move(metrics));
        }

        bool crc_correction::crc_fits(const std::vector<uint8_t> &nibbles) const {
            const auto byte = [&](int i) { return nibbles[2 * i] | nibbles[2 * i + 1] << 4; };
            const auto data = [&](int i) { return byte(i) ^ whitening_seq[i]; };
            uint16_t crc = 0;
            for (int i = 0; i < m_pay_len - 2; i++) {
                crc ^= data(i) << 8;
                for (int bit = 0; bit < 8; bit++)
                    crc = crc & 0x8000 ? (crc << 1) ^ 0x1021 : crc << 1;
            }
            // The last two bytes are only added, a 1-byte payload has only the low one
            crc ^= data(m_pay_len - 1);
            if (m_pay_len > 1)
                crc ^= data(m_pay_len - 2) << 8;
            return crc == (byte(m_pay_len) | byte(m_pay_len + 1) << 8);
        }

        std::vector<block_decoder::candidate> crc_correction::candidates(size_t block) const {
            // The others are less likely than a wrong frame that fits by accident
            const float least_metric = m_blocks[block].metric + std::log(CRC_CHANCE) / SLOPE;
            std::vector<block_decoder::candidate> list;
            for (const block_decoder::block_metrics &metrics : m_metrics[block])
                for (block_decoder::candidate &c : m_decoder.list(metrics, metrics.size() - 4, N_CANDIDATES, least_metric))
                    list.push_back(std::move(c));
            if (m_metrics[block].size() > 1) {
                // The same block can be found at several offsets, the highest metric counts
                std::stable_sort(list.begin(), list.end(), [](const auto &a, const auto &b) { return a.metric > b.metric; });
                std::set<std::vector<uint32_t>> found;
                list.erase(std::remove_if(list.begin(), list.end(), [&](const auto &c) { return !found.insert(c.values).second; }), list.end());
            }
            return list;
        }

        bool crc_correction::correct() {
            struct replacement {
                float weight;
                size_t block;
                std::vector<uint32_t> values;
                std::vector<uint8_t> nibbles;
            };
            std::vector<replacement> fitting;
            // The weight of a block is its likelihood relative to the best one. The product of the sums over all
            // candidates is the weight of all possible frames, and a small share of them fits by accident.
            float chance = CRC_CHANCE;
            for (size_t b = 0; b < m_blocks.size(); b++) {
                const std::vector<block_decoder::candidate> list = candidates(b);
                float sum = 0;
                for (const block_decoder::candidate &c : list) {
                    const float weight = std::exp(-SLOPE * (list[0].metric - c.metric));
                    sum += weight;
                    if (c.values == m_blocks[b].values)
                        continue;
                    std::vector<uint8_t> nibbles = m_nibbles;
                    write_nibbles(c.values, m_bits, 0, &nibbles[m_first_nibbles + b * m_bits]);
                    if (!crc_fits(nibbles))
                        continue;
                    nibbles.resize(2 * (m_pay_len + 2));  // without padding, which doesn't matter
                    if (std::none_of(fitting.begin(), fitting.end(), [&](const replacement &r) { return r.nibbles == nibbles; }))
                        fitting.push_back({weight, b, c.values, std::move(nibbles)});
                }
                chance *= sum;
                if (chance > 1 / MIN_PROBABILITY - 1)  // not even the highest weight, 1, would be enough
                    return false;
            }
            if (fitting.empty())
                return false;
            float total = chance;
            for (const replacement &r : fitting)
                total += r.weight;
            const auto best = std::max_element(fitting.begin(), fitting.end(), [](const auto &a, const auto &b) { return a.weight < b.weight; });
            if (best->weight < MIN_PROBABILITY * total)
                return false;
            m_blocks[best->block].values = best->values;
            return true;
        }

        std::vector<std::vector<uint32_t>> crc_correction::finish() {
            const bool complete = m_nibbles.size() >= 2 * (size_t)(m_pay_len + 2);
            m_corrected = complete && !crc_fits(m_nibbles) && correct();
            m_metrics.clear();
            std::vector<std::vector<uint32_t>> values;
            for (block_decoder::candidate &block : m_blocks)
                values.push_back(std::move(block.values));
            m_blocks.clear();
            return values;
        }

    } /* namespace lora_sdr */
} /* namespace gr */
