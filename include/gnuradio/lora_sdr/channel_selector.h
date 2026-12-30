/* -*- c++ -*- */
/*
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#ifndef INCLUDED_LORA_SDR_CHANNEL_SELECTOR_H
#define INCLUDED_LORA_SDR_CHANNEL_SELECTOR_H

#include <gnuradio/lora_sdr/api.h>
#include <gnuradio/sync_decimator.h>
#include <vector>

namespace gr {
  namespace lora_sdr {

    /*!
     * \brief Takes one channel out of a signal with several channels: shifts it to 0 Hz, filters it and reduces the sampling rate
     * \ingroup lora_sdr
     *
     * The same as a freq_xlating_fir_filter, but with exact times: that one moves an rx_time tag to an output sample without
     * changing the time in it, so the time of a frame can be wrong by the filter's delay and by one output sample.
     * Output sample m is the signal at the position m * decimation - (number of taps - 1) / 2 of the input. For each rx_time tag,
     * the first output sample from its position on gets a tag with its own time. Other tags are not passed on.
     */
    class LORA_SDR_API channel_selector : virtual public gr::sync_decimator
    {
     public:
      typedef std::shared_ptr<channel_selector> sptr;

      /*!
       * \brief Return a shared_ptr to a new instance of lora_sdr::channel_selector.
       *
       * \param samp_rate sampling rate of the input in Hz
       * \param offset middle of the channel in the input in Hz, can be negative
       * \param decimation number of input samples for each output sample
       * \param taps symmetrical taps of the low-pass filter at the sampling rate of the input, an odd number of them
       */
      static sptr make(double samp_rate, double offset, int decimation, const std::vector<float> &taps);
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_CHANNEL_SELECTOR_H */
