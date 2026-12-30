#ifndef INCLUDED_LORA_SDR_CHANNEL_FILTER_IMPL_H
#define INCLUDED_LORA_SDR_CHANNEL_FILTER_IMPL_H

#include <gnuradio/filter/fft_filter.h>
#include <gnuradio/lora_sdr/channel_filter.h>

namespace gr {
  namespace lora_sdr {

    class channel_filter_impl : public channel_filter
    {
     private:
      gr::filter::kernel::fft_filter_ccf m_filter;
      int m_delay; ///< of the signal in the filter, in samples
      bool m_pass_tags; ///< all of them, not only rx_time

     public:
      channel_filter_impl(const std::vector<float> &taps, bool pass_tags);

      int work(int noutput_items, gr_vector_const_void_star &input_items, gr_vector_void_star &output_items);
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_CHANNEL_FILTER_IMPL_H */
