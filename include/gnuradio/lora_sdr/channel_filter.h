/* -*- c++ -*- */
/*
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#ifndef INCLUDED_LORA_SDR_CHANNEL_FILTER_H
#define INCLUDED_LORA_SDR_CHANNEL_FILTER_H

#include <gnuradio/lora_sdr/api.h>
#include <gnuradio/sync_block.h>
#include <vector>

namespace gr {
  namespace lora_sdr {

    /*!
     * \brief Filter in front of frame_sync, with both signals frame_sync needs: the filtered one, and the unfiltered one with
     *        the same delay
     * \ingroup lora_sdr
     *
     * The same as an fft_filter and a delay side by side. But frame_sync then gets each signal from another block and has to
     * wait for both, in many small portions. This costs more CPU time than the filter, above all with several receivers.
     *
     * Tags go to the first output only, with the delay of the signal. With the tag propagation policy TPP_DONT, there are none.
     */
    class LORA_SDR_API channel_filter : virtual public gr::sync_block
    {
     public:
      typedef std::shared_ptr<channel_filter> sptr;

      /*!
       * \brief Return a shared_ptr to a new instance of lora_sdr::channel_filter.
       *
       * \param taps symmetrical taps of the filter, an odd number of them
       * \param pass_tags pass on all tags. Otherwise only rx_time, which tells the time of a sample.
       */
      static sptr make(const std::vector<float> &taps, bool pass_tags = true);
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_CHANNEL_FILTER_H */
