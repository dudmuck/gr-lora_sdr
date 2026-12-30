#ifndef INCLUDED_LORA_SDR_CHANNEL_SELECTOR_IMPL_H
#define INCLUDED_LORA_SDR_CHANNEL_SELECTOR_IMPL_H

#include <gnuradio/blocks/rotator.h>
#include <gnuradio/filter/fir_filter.h>
#include <gnuradio/lora_sdr/channel_selector.h>

namespace gr {
  namespace lora_sdr {

    class channel_selector_impl : public channel_selector
    {
     private:
      const double m_samp_rate; ///< of the input
      const uint64_t m_delay; ///< of the signal in the filter, in samples of the input
      gr::filter::kernel::fir_filter_ccc m_filter; ///< around the channel, before it is shifted
      gr::blocks::rotator m_rotator; ///< shifts the output samples

      void move_time_tags(int n_input);

     public:
      channel_selector_impl(double samp_rate, double offset, int decimation, const std::vector<float> &taps);

      int work(int noutput_items, gr_vector_const_void_star &input_items, gr_vector_void_star &output_items);
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_CHANNEL_SELECTOR_IMPL_H */
