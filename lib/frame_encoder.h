#ifndef INCLUDED_LORA_SDR_FRAME_ENCODER_H
#define INCLUDED_LORA_SDR_FRAME_ENCODER_H

#include <cstdint>
#include <vector>

namespace gr {
  namespace lora_sdr {

    /// Values of the symbols that carry header, payload and CRC: what the blocks from whitening to gray_demap do.
    /// Without long interleaving, and with the SF5 and SF6 format of SX126x, SX128x, LR11xx and LR20xx.
    std::vector<uint32_t> encode_frame(const std::vector<uint8_t> &payload, uint8_t sf, uint8_t cr, bool has_crc, bool impl_head, bool ldro);

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_FRAME_ENCODER_H */
