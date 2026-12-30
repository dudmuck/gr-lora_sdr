/* -*- c++ -*- */
/* 
 * Copyright 2020 <+YOU OR YOUR COMPANY+>.
 * 
 * This is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 3, or (at your option)
 * any later version.
 * 
 * This software is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 * 
 * You should have received a copy of the GNU General Public License
 * along with this software; see the file COPYING.  If not, write to
 * the Free Software Foundation, Inc., 51 Franklin Street,
 * Boston, MA 02110-1301, USA.
 */


#ifndef INCLUDED_LORA_SDR_FRAME_SYNC_H
#define INCLUDED_LORA_SDR_FRAME_SYNC_H

#include <gnuradio/lora_sdr/api.h>
#include <gnuradio/block.h>

namespace gr {
  namespace lora_sdr {

    /*!
     * \brief Detects the preamble of a frame, estimates the carrier, time and clock offsets, and gives out the symbols
     *        of the frame with one sample per chip
     * \ingroup lora_sdr
     *
     * The second input is optional. When the first one comes from a channel filter, this is the signal in front of that
     * filter, delayed as much as in the filter: samples with the same index belong together. The symbols after the preamble
     * are then taken from there, through a narrow filter around the carrier of the frame. This receives weaker frames when
     * the carrier is not in the middle of the channel, where the channel filter cuts off a part of the signal. It needs at
     * least 2 samples per chip.
     *
     */
    class LORA_SDR_API frame_sync : virtual public gr::block
    {
     public:
      typedef std::shared_ptr<frame_sync> sptr;

      /*!
       * \brief Return a shared_ptr to a new instance of lora_sdr::frame_sync.
       *
       * To avoid accidental use of raw pointers, lora_sdr::frame_sync's
       * constructor is in a private implementation
       * class. lora_sdr::frame_sync::make is the public interface for
       * creating new instances.
       *
       * \param legacy_sf56 use the SX127x frame format at SF5 and SF6: no fine-synchronisation
       *        symbols, and a first block at reduced rate. SX127x only have SF6, with implicit
       *        header and without long interleaving. The default is the format of SX126x, SX128x,
       *        LR11xx and LR20xx. No effect from SF7 on.
       * \param invert_iq the spectrum of the signal is mirrored, i.e. its preamble consists of downchirps:
       *        transceivers set to inverted IQ, except for the LR20xx at 203, 406 and 812 kHz, where it is
       *        the one set to standard IQ.
       * \param carrier_search only with the second input: when the normal search for the end of a preamble comes near to its
       *        limit, look for it in the second input, too, with filters around carriers beside the middle of the channel.
       *        This finds more weak frames there, but needs more computing time.
       */
      static sptr make(uint32_t center_freq, uint32_t bandwidth, uint8_t sf, bool impl_head, std::vector<uint16_t> sync_word, uint8_t os_factor, uint16_t preamble_len, bool legacy_sf56 = false, bool invert_iq = false, bool carrier_search = true);
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_FRAME_SYNC_H */

