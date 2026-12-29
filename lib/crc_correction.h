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
     *  same metric. So one block at a time is replaced by its next best candidates, the closest ones first, until the
     *  CRC fits.
     *
     *  Every attempt is another chance for a wrong frame to fit by accident. Therefore nothing is replaced
     *   - when there are as many close candidates as in noise, or
     *   - when two different ones fit and are about equally good. The CRC doesn't cover the last two bytes of the
     *     payload, they are only added to it. The same error in both isn't noticed, so several candidates of the last
     *     blocks can fit. If their lists are too short to see the next one, nothing is replaced there, either.
     */
    class crc_correction
    {
    public:
      static constexpr size_t N_CANDIDATES = 16;  ///< per block, for block_decoder::decode()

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

      /// Add the next block, given by its candidates
      void add_block(std::vector<block_decoder::candidate> candidates);

      /// Number of blocks added
      size_t size() const { return m_blocks.size(); }

      /// Values of the symbols of all blocks except the first one, corrected if possible
      std::vector<std::vector<uint32_t>> finish();

      /// Whether the last finish() replaced a block
      bool corrected() const { return m_corrected; }

    private:
      std::vector<uint8_t> m_nibbles;  ///< whitened payload, CRC and padding, from the best candidates
      size_t m_first_nibbles = 0;      ///< how many of them are in the first block
      int m_bits = 0;
      int m_pay_len = 0;
      bool m_corrected = false;
      std::vector<std::vector<block_decoder::candidate>> m_blocks;

      /// Nibbles of a block from number skip on: bit c of the first four symbols is nibble c
      static void write_nibbles(const std::vector<uint32_t> &values, int bits, int skip, uint8_t *out);
      void write_candidate(size_t block, size_t candidate, std::vector<uint8_t> &nibbles) const;
      bool crc_fits(const std::vector<uint8_t> &nibbles) const;
      /// Look for the block to replace and its new value. Returns false if there is none.
      bool find(size_t &block, size_t &candidate) const;
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_CRC_CORRECTION_H */
