#include "frame_encoder.h"
#include "tables.h"
#include <gnuradio/lora_sdr/utilities.h>

namespace gr {
  namespace lora_sdr {

    namespace {

      uint32_t parity(uint32_t bits)
      {
        uint32_t result = 0;
        for (; bits; bits &= bits - 1)
          result ^= 1;
        return result;
      }

      void add_header(std::vector<uint8_t> &nibbles, uint8_t pay_len, uint8_t cr, bool has_crc)
      {
        const uint32_t header = pay_len << 4 | cr << 1 | has_crc;
        for (int shift = 8; shift >= 0; shift -= 4)
          nibbles.push_back(header >> shift & 0x0F);
        nibbles.push_back(parity(header & 0xF00));
        nibbles.push_back(parity(header & 0x8E1) << 3 | parity(header & 0x49A) << 2 | parity(header & 0x257) << 1 | parity(header & 0x12F));
      }

      uint16_t payload_crc(const std::vector<uint8_t> &payload)
      {
        // Of all bytes but the last two, which are added at the end. A payload of 1 byte has only the low one.
        uint16_t crc = 0;
        for (size_t i = 0; i + 2 < payload.size(); i++)
        {
          crc ^= payload[i] << 8;
          for (int bit = 0; bit < 8; bit++)
            crc = crc & 0x8000 ? crc << 1 ^ 0x1021 : crc << 1;
        }
        crc ^= payload.back();
        if (payload.size() > 1)
          crc ^= payload[payload.size() - 2] << 8;
        return crc;
      }

      /// Codeword of 4 + cr bits. The data comes first, least significant bit in front.
      uint32_t add_parity(uint8_t nibble, uint8_t cr)
      {
        const uint32_t data = (nibble & 1) << 3 | (nibble & 2) << 1 | (nibble & 4) >> 1 | (nibble & 8) >> 3;
        if (cr == 1)
          return data << 1 | parity(nibble);
        const uint32_t check = parity(nibble & 0x7) << 3 | parity(nibble & 0xE) << 2 | parity(nibble & 0xB) << 1 | parity(nibble & 0xD);
        return (data << 4 | check) >> (4 - cr);
      }
    }

    std::vector<uint32_t> encode_frame(const std::vector<uint8_t> &payload, uint8_t sf, uint8_t cr, bool has_crc, bool impl_head, bool ldro)
    {
      std::vector<uint8_t> nibbles;
      if (!impl_head)
        add_header(nibbles, payload.size(), cr, has_crc);
      for (size_t i = 0; i < payload.size(); i++)
      {
        const uint8_t byte = payload[i] ^ whitening_seq[i];
        nibbles.push_back(byte & 0x0F);
        nibbles.push_back(byte >> 4);
      }
      if (has_crc)
      {
        const uint16_t crc = payload_crc(payload);
        for (int shift = 0; shift < 16; shift += 4)
          nibbles.push_back(crc >> shift & 0x0F);
      }

      std::vector<uint32_t> symbols;
      for (size_t start = 0; start < nibbles.size();)
      {
        // One block: n_bits codewords become cw_len symbols with n_bits bits each. The first one has the lowest coding rate.
        const bool first = start == 0;
        const uint8_t block_cr = first ? 4 : cr, cw_len = 4 + block_cr;
        const uint8_t n_bits = first ? first_block_codewords(sf, false) : ldro ? sf - 2 : sf;
        std::vector<uint32_t> codewords(n_bits, 0);
        for (uint8_t i = 0; i < n_bits && start + i < nibbles.size(); i++)
          codewords[i] = add_parity(nibbles[start + i], block_cr);
        start += n_bits;
        for (uint8_t i = 0; i < cw_len; i++)
        {
          uint32_t symbol = 0;
          for (uint8_t j = 0; j < n_bits; j++)
            symbol = symbol << 1 | (codewords[mod(i - j - 1, n_bits)] >> (cw_len - 1 - i) & 1);
          if (n_bits < sf) // reduced rate: a parity bit and a zero
            symbol = symbol << 2 | parity(symbol) << 1;
          for (uint8_t shift = 1; shift < sf; shift <<= 1) // from Gray code
            symbol ^= symbol >> shift;
          symbols.push_back((symbol + 1) % (1u << sf));
        }
      }
      return symbols;
    }

  } // namespace lora_sdr
} // namespace gr
