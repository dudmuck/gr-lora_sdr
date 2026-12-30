#ifdef HAVE_CONFIG_H
#include "config.h"
#endif

#include "channel_selector_impl.h"

#include <gnuradio/expj.h>
#include <gnuradio/io_signature.h>
#include <gnuradio/lora_sdr/utilities.h>
#include <stdexcept>

namespace gr {
    namespace lora_sdr {

        channel_selector::sptr channel_selector::make(double samp_rate, double offset, int decimation, const std::vector<float> &taps) {
            if (!(samp_rate > 0) || decimation < 1)
                throw std::invalid_argument("channel_selector: samp_rate and decimation have to be positive");
            if (taps.size() % 2 == 0) // the delay would be between two samples
                throw std::invalid_argument("channel_selector: the number of taps has to be odd");
            return gnuradio::get_initial_sptr(new channel_selector_impl(samp_rate, offset, decimation, taps));
        }

        /// The low-pass filter, shifted to the channel
        static std::vector<gr_complex> shift_taps(const std::vector<float> &taps, double cycles_per_sample) {
            std::vector<gr_complex> shifted;
            for (size_t i = 0; i < taps.size(); i++)
                shifted.push_back((gr_complex)std::polar((double)taps[i], 2 * M_PI * std::remainder(cycles_per_sample * i, 1)));
            return shifted;
        }

        channel_selector_impl::channel_selector_impl(double samp_rate, double offset, int decimation, const std::vector<float> &taps)
            : gr::sync_decimator("channel_selector",
                                 gr::io_signature::make(1, 1, sizeof(gr_complex)),
                                 gr::io_signature::make(1, 1, sizeof(gr_complex)),
                                 decimation),
              m_samp_rate(samp_rate), m_delay(taps.size() / 2), m_filter(shift_taps(taps, offset / samp_rate)) {
            m_rotator.set_phase_incr((gr_complex)std::polar(1.0, -2 * M_PI * std::remainder(offset / samp_rate * decimation, 1)));
            set_history(taps.size());
            set_tag_propagation_policy(TPP_DONT);
        }

        void channel_selector_impl::move_time_tags(int n_input) {
            std::vector<tag_t> tags;
            get_tags_in_range(tags, 0, nitems_read(0), nitems_read(0) + n_input, pmt::string_to_symbol("rx_time"));
            for (tag_t &tag : tags) {
                if (!pmt::is_tuple(tag.value) || pmt::length(tag.value) != 2)
                    continue;
                const uint64_t position = tag.offset + m_delay; // of the filter's last sample when its middle is at the tag
                tag.offset = (position + decimation() - 1) / decimation();
                tag.value = time_after(pmt::to_uint64(pmt::tuple_ref(tag.value, 0)), pmt::to_double(pmt::tuple_ref(tag.value, 1)),
                                       (tag.offset * decimation() - position) / m_samp_rate);
                add_item_tag(0, tag);
            }
        }

        int channel_selector_impl::work(int noutput_items,
                                        gr_vector_const_void_star &input_items,
                                        gr_vector_void_star &output_items) {
            gr_complex *out = (gr_complex *)output_items[0];
            m_filter.filterNdec(out, (const gr_complex *)input_items[0], noutput_items, decimation());
            m_rotator.rotateN(out, out, noutput_items);
            move_time_tags(noutput_items * decimation());
            return noutput_items;
        }

    } // namespace lora_sdr
} // namespace gr
