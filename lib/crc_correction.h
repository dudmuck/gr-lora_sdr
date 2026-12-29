#ifndef INCLUDED_LORA_SDR_CRC_CORRECTION_H
#define INCLUDED_LORA_SDR_CRC_CORRECTION_H

#include "block_decoder.h"

#include <cstddef>
#include <cstdint>
#include <vector>

namespace gr {
  namespace lora_sdr {

    /**
     *  \brief  Second attempt at a frame with a wrong CRC.
     *
     *  Near the sensitivity limit, usually only one block of such a frame is wrong, and the right one had almost the
     *  same metric. So one block is replaced by another candidate that makes the CRC fit.
     *
     *  Other candidates can fit, too: by accident, as many are tried, or because the CRC doesn't cover the last two
     *  bytes of the payload. They are only added to it, so the same error in both isn't noticed. Therefore a block is
     *  only replaced when the new one is much more likely than everything else that fits.
     */
    class crc_correction
    {
    public:
      explicit crc_correction(const block_decoder &decoder) : m_decoder(decoder) {}

      /**
       *  \brief  Start a frame
       *
       *  \param  first_block
       *          Values of the symbols of the first block
       *  \param  first_bits
       *          Bits per symbol in the first block
       *  \param  header_nibbles
       *          Length of the explicit header, 0 without one
       *  \param  bits
       *          Bits per symbol in the other blocks
       *  \param  pay_len
       *          Payload length in bytes, without the CRC
       */
      void start(const std::vector<uint32_t> &first_block, int first_bits, int header_nibbles, int bits, int pay_len);

      /**
       *  \brief  Add the next block
       *
       *  \param  best
       *          The decoded block
       *  \param  metrics
       *          What it was decoded from, for each offset that was tried
       */
      void add_block(block_decoder::candidate best, std::vector<block_decoder::block_metrics> metrics);

      /// Number of blocks added
      size_t size() const { return m_blocks.size(); }

      /// Values of the symbols of all blocks except the first one, corrected if possible
      std::vector<std::vector<uint32_t>> finish();

      /// Whether the last finish() replaced a block
      bool corrected() const { return m_corrected; }

    private:
      const block_decoder &m_decoder;
      std::vector<uint8_t> m_nibbles;  ///< whitened payload, CRC and padding, as decoded
      size_t m_first_nibbles = 0;      ///< how many of them are in the first block
      int m_bits = 0;
      int m_pay_len = 0;
      bool m_corrected = false;
      std::vector<block_decoder::candidate> m_blocks;
      std::vector<std::vector<block_decoder::block_metrics>> m_metrics;  ///< of the blocks

      /// Nibbles of a block from number skip on: bit c of the first four symbols is nibble c
      static void write_nibbles(const std::vector<uint32_t> &values, int bits, int skip, uint8_t *out);
      bool crc_fits(const std::vector<uint8_t> &nibbles) const;
      /// Candidates for a block in descending order of their metric, as far as they matter
      std::vector<block_decoder::candidate> candidates(size_t block) const;
      /// Replace the block that is most likely wrong. Returns false if that isn't certain enough.
      bool correct();
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_CRC_CORRECTION_H */
