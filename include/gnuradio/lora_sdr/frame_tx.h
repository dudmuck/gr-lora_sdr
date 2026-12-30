/* -*- c++ -*- */
/*
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#ifndef INCLUDED_LORA_SDR_FRAME_TX_H
#define INCLUDED_LORA_SDR_FRAME_TX_H

#include <gnuradio/lora_sdr/api.h>
#include <gnuradio/sync_block.h>
#include <vector>

namespace gr {
  namespace lora_sdr {

    /*!
     * \brief Transmitter in one block. Each frame can have its own spreading factor, bandwidth, frequency and time.
     * \ingroup lora_sdr
     *
     * For gateways, which answer each device with other settings. lora_sdr_lora_tx makes the same frames with fixed settings,
     * and also those with long interleaving and the SF6 format of the SX127x.
     *
     * The message port in takes payloads: a string (PMT symbol), or a PDU with 1 to 255 bytes (u8vector). The dictionary of
     * a PDU can contain:
     * - sf, bw: spreading factor and bandwidth in Hz, instead of those of the block
     * - center_freq: carrier frequency in Hz. The samples don't depend on it. It is for the radio block.
     * - tx_time: time for the first sample of the frame, a tuple of whole seconds and the fraction of a second
     *
     * The names are those of the receivers' PDUs. Other entries are ignored. A PDU with a wrong entry isn't sent.
     *
     * Output: the frames, in the order of the messages and with nothing in between. The first sample of each has a tag
     * frame_len with the number of samples, and tags tx_freq and tx_time if the PDU has center_freq and tx_time.
     */
    class LORA_SDR_API frame_tx : virtual public gr::sync_block
    {
     public:
      typedef std::shared_ptr<frame_tx> sptr;

      /*!
       * \brief Return a shared_ptr to a new instance of lora_sdr::frame_tx.
       *
       * \param samp_rate a multiple of each bandwidth
       * \param sf spreading factor of frames that have none in their message, 5 to 12
       * \param bw their bandwidth in Hz
       * \param cr coding rate, 0 to 4 for 4/4 to 4/8
       * \param has_crc whether the payload has a CRC. Downlinks of LoRaWAN have none.
       * \param impl_head without the header
       * \param ldro_mode low data rate optimisation: 0 off, 1 on, 2 depending on spreading factor and bandwidth
       * \param sync_word as one byte or as the values of both symbols
       * \param preamble_len number of upchirps in front of the sync word
       * \param invert_iq mirror the spectrum, as for downlinks of LoRaWAN
       */
      static sptr make(uint32_t samp_rate, uint8_t sf = 7, uint32_t bw = 125000, uint8_t cr = 1, bool has_crc = true,
                       bool impl_head = false, uint8_t ldro_mode = 2, std::vector<uint16_t> sync_word = {0x12},
                       uint16_t preamble_len = 8, bool invert_iq = false);
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_FRAME_TX_H */
