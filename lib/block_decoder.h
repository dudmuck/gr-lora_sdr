#ifndef INCLUDED_LORA_SDR_BLOCK_DECODER_H
#define INCLUDED_LORA_SDR_BLOCK_DECODER_H

#include <array>
#include <cstdint>
#include <vector>

namespace gr {
  namespace lora_sdr {

    /**
     *  \brief  Soft decoder for a whole interleaver block of 4 + CR symbols (CR 4/5 to 4/8).
     *
     *  The diagonal interleaver puts one bit of every code word in each symbol. With the bits of symbol i rotated
     *  by i, bit c of every symbol belongs to code word c, so the block is one code word of the Hamming (or, at
     *  CR 4/5, parity) code whose elements are whole symbols: four of them determine the others.
     *
     *  The decoder looks for the valid block with the highest sum of symbol metrics. A wrong symbol then competes
     *  with its true value as a whole, instead of spoiling every code word with some of its bits.
     *
     *  Trying all blocks takes 2^(4 SF) steps. It tries those where four symbols that determine the block have one
     *  of their best values. In simulations this finds practically always the same block as the complete search.
     */
    class block_decoder
    {
    public:
      /// For every symbol of a block (4 + cr), the metric of all its values
      typedef std::vector<std::vector<float>> block_metrics;

      /// A valid block
      struct candidate {
        float metric;
        std::vector<uint32_t> values;  ///< of its 4 + cr symbols
      };

      block_decoder();

      /**
       *  \brief  Find the best block
       *
       *  \param  metrics
       *          For every symbol of the block (4 + cr), the metric of all 2^n_bits values. The value is the Gray
       *          mapped symbol, rotated with rotate(). Higher is more likely, and the metrics of a block are added.
       *  \param  cr
       *          Coding rate, 1 to 4
       */
      candidate decode(const block_metrics &metrics, int cr) const;

      /**
       *  \brief  Find the best blocks with a metric above least_metric, in descending order. This tries more values
       *  than decode().
       *
       *  \param  max_blocks
       *          Length of the list
       */
      std::vector<candidate> list(const block_metrics &metrics, int cr, size_t max_blocks, float least_metric) const;

      /// Rotate the n_bits bits of a Gray mapped symbol, so that bit c belongs to code word c in every symbol
      static uint32_t rotate(uint32_t value, uint32_t symb_idx, uint32_t n_bits)
      {
        symb_idx %= n_bits;
        return ((value << symb_idx) | (value >> (n_bits - symb_idx))) & ((1u << n_bits) - 1);
      }

    private:
      /// Four symbols that determine the block
      struct info_set {
        std::array<int, 4> symb;     ///< their positions
        std::array<uint8_t, 8> sum;  ///< which of them (bit mask) add up to each symbol of the block
      };
      std::array<std::vector<info_set>, 4> m_info_sets; ///< for CR 1 to 4

      /// n_best: values that are tried when one, two or three of four symbols don't have their best value
      std::vector<candidate> search(const block_metrics &metrics, int cr, const int (&n_best)[3], size_t max_blocks, float least_metric) const;

      /// Data symbols (bit mask) that add up to symbol j of a block, as in the Hamming encoder
      static uint8_t generator(int cr, int j);
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_BLOCK_DECODER_H */
