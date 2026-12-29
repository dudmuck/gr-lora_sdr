#include "crc_correction.h"
#include "tables.h"

#include <algorithm>
#include <utility>

namespace gr {
    namespace lora_sdr {

        // Differences between the metrics of two blocks. The metrics are relative to the noise amplitude.
        static const float MAX_LOSS = 1;            // from the best block to its replacement
        static const float MARGIN = 0.5;            // from the replacement to the next one that fits, too
        static const float CLOSE = 0.5;             // from the best block to those that are counted
        static const float MAX_CLOSE_BLOCKS = 2.5;  // of them per block. Noise has at least 5.

        void crc_correction::write_nibbles(const std::vector<uint32_t> &values, int bits, int skip, uint8_t *out) {
            for (int c = skip; c < bits; c++) {
                uint8_t nibble = 0;
                for (int i = 0; i < 4; i++)
                    nibble |= ((values[i] >> c) & 1) << i;
                *out++ = nibble;
            }
        }

        void crc_correction::write_candidate(size_t block, size_t candidate, std::vector<uint8_t> &nibbles) const {
            write_nibbles(m_blocks[block][candidate].values, m_bits, 0, &nibbles[m_first_nibbles + block * m_bits]);
        }

        void crc_correction::start(const std::vector<uint32_t> &first_block, int first_bits, int header_nibbles, int bits, int pay_len) {
            m_blocks.clear();
            m_bits = bits;
            m_pay_len = pay_len;
            m_first_nibbles = std::max(0, first_bits - header_nibbles);
            m_nibbles.assign(m_first_nibbles, 0);
            write_nibbles(first_block, first_bits, header_nibbles, m_nibbles.data());
        }

        void crc_correction::add_block(std::vector<block_decoder::candidate> candidates) {
            m_blocks.push_back(std::move(candidates));
            m_nibbles.resize(m_nibbles.size() + m_bits);
            write_candidate(m_blocks.size() - 1, 0, m_nibbles);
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

        bool crc_correction::find(size_t &block, size_t &candidate) const {
            const size_t end = 2 * std::max(0, m_pay_len - 2);  // here start the last two bytes and the CRC
            struct option {
                float loss;
                size_t block, candidate;
            };
            std::vector<option> options;
            size_t n_close = 0;
            float reach = MAX_LOSS + MARGIN;  // up to this loss, the lists of the last blocks are complete
            for (size_t b = 0; b < m_blocks.size(); b++) {
                const std::vector<block_decoder::candidate> &list = m_blocks[b];
                if (list.size() == N_CANDIDATES && m_first_nibbles + (b + 1) * m_bits > end)
                    reach = std::min(reach, list[0].metric - list.back().metric);
                for (size_t c = 1; c < list.size(); c++) {
                    const float loss = list[0].metric - list[c].metric;
                    n_close += loss < CLOSE;
                    if (loss < MAX_LOSS + MARGIN)
                        options.push_back({loss, b, c});
                }
            }
            if (n_close > MAX_CLOSE_BLOCKS * m_blocks.size())
                return false;
            std::sort(options.begin(), options.end(), [](const option &a, const option &b) { return a.loss < b.loss; });

            std::vector<uint8_t> found;
            float found_loss = 0;
            for (const option &o : options) {
                if (o.loss >= (found.empty() ? MAX_LOSS : found_loss + MARGIN))
                    break;
                std::vector<uint8_t> nibbles = m_nibbles;
                write_candidate(o.block, o.candidate, nibbles);
                if (!crc_fits(nibbles))
                    continue;
                nibbles.resize(2 * (m_pay_len + 2));  // the padding doesn't matter
                if (found.empty()) {
                    found = std::move(nibbles);
                    found_loss = o.loss;
                    block = o.block;
                    candidate = o.candidate;
                } else if (nibbles != found) {
                    return false;
                }
            }
            if (found.empty())
                return false;
            const bool end_changed = !std::equal(found.begin() + end, found.end(), m_nibbles.begin() + end);
            return !end_changed || reach >= found_loss + MARGIN;
        }

        std::vector<std::vector<uint32_t>> crc_correction::finish() {
            std::vector<std::vector<uint32_t>> values;
            for (const std::vector<block_decoder::candidate> &list : m_blocks)
                values.push_back(list[0].values);
            size_t block, candidate;
            const bool complete = m_nibbles.size() >= 2 * (size_t)(m_pay_len + 2);
            m_corrected = complete && !crc_fits(m_nibbles) && find(block, candidate);
            if (m_corrected)
                values[block] = m_blocks[block][candidate].values;
            m_blocks.clear();
            return values;
        }

    } /* namespace lora_sdr */
} /* namespace gr */
