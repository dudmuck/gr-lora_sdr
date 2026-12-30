#ifdef HAVE_CONFIG_H
#include "config.h"
#endif

#include "channel_filter_impl.h"

#include <algorithm>
#include <gnuradio/io_signature.h>
#include <stdexcept>

namespace gr {
    namespace lora_sdr {

        channel_filter::sptr channel_filter::make(const std::vector<float> &taps, bool pass_tags) {
            return gnuradio::get_initial_sptr(new channel_filter_impl(taps, pass_tags));
        }

        channel_filter_impl::channel_filter_impl(const std::vector<float> &taps, bool pass_tags)
            : gr::sync_block("channel_filter",
                             gr::io_signature::make(1, 1, sizeof(gr_complex)),
                             gr::io_signature::make(1, 2, sizeof(gr_complex))),
              m_filter(1, taps), m_delay(taps.size() / 2), m_pass_tags(pass_tags) {
            if (taps.size() % 2 == 0) // the delay would be between two samples
                throw std::invalid_argument("channel_filter: the number of taps has to be odd");
            set_output_multiple(m_filter.set_taps(taps));
            set_history(m_delay + 1);
            set_tag_propagation_policy(TPP_CUSTOM);
        }

        int channel_filter_impl::work(int noutput_items,
                                      gr_vector_const_void_star &input_items,
                                      gr_vector_void_star &output_items) {
            const gr_complex *in = (const gr_complex *)input_items[0]; // begins with the samples of the delay
            m_filter.filter(noutput_items, in + m_delay, (gr_complex *)output_items[0]);
            if (output_items.size() > 1)
                std::copy_n(in, noutput_items, (gr_complex *)output_items[1]);

            if (tag_propagation_policy() == TPP_CUSTOM) {
                std::vector<tag_t> tags;
                if (m_pass_tags)
                    get_tags_in_window(tags, 0, 0, noutput_items);
                else
                    get_tags_in_window(tags, 0, 0, noutput_items, pmt::string_to_symbol("rx_time"));
                for (tag_t &tag : tags) {
                    tag.offset += m_delay;
                    add_item_tag(0, tag);
                }
            }
            return noutput_items;
        }

    } // namespace lora_sdr
} // namespace gr
