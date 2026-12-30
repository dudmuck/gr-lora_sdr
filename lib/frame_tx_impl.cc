#ifdef HAVE_CONFIG_H
#include "config.h"
#endif

#include "frame_tx_impl.h"
#include "frame_encoder.h"
#include <gnuradio/io_signature.h>
#include <gnuradio/lora_sdr/utilities.h>
#include <stdexcept>

namespace gr {
  namespace lora_sdr {

    frame_tx::sptr frame_tx::make(uint32_t samp_rate, uint8_t sf, uint32_t bw, uint8_t cr, bool has_crc, bool impl_head, uint8_t ldro_mode,
                                  std::vector<uint16_t> sync_word, uint16_t preamble_len, bool invert_iq)
    {
      return gnuradio::get_initial_sptr(new frame_tx_impl(samp_rate, sf, bw, cr, has_crc, impl_head, ldro_mode, sync_word, preamble_len, invert_iq));
    }

    frame_tx_impl::frame_tx_impl(uint32_t samp_rate, uint8_t sf, uint32_t bw, uint8_t cr, bool has_crc, bool impl_head, uint8_t ldro_mode,
                                 std::vector<uint16_t> sync_word, uint16_t preamble_len, bool invert_iq)
        : gr::sync_block("frame_tx", gr::io_signature::make(0, 0, 0), gr::io_signature::make(1, 1, sizeof(gr_complex))),
          m_samp_rate(samp_rate), m_sf(sf), m_bw(bw), m_cr(cr), m_has_crc(has_crc), m_impl_head(impl_head), m_ldro_mode(ldro_mode),
          m_sync_word(sync_word), m_preamble_len(preamble_len), m_invert_iq(invert_iq),
          m_chirp(0), m_position(0), m_upchirp_sf(0), m_os_factor(0)
    {
      const std::string error = settings_error(sf, bw);
      if (!error.empty())
        throw std::invalid_argument("frame_tx: " + error);
      if (cr > 4)
        throw std::invalid_argument("frame_tx: the coding rate must be 0 to 4. For long interleaving, use lora_sdr_lora_tx");
      if (ldro_mode > AUTO)
        throw std::invalid_argument("frame_tx: ldro_mode must be 0 to 2");
      if (sync_word.size() != 1 && sync_word.size() != 2)
        throw std::invalid_argument("frame_tx: the sync word must be one byte or the values of two symbols");
      message_port_register_in(pmt::mp("in"));
      set_msg_handler(pmt::mp("in"), [this](pmt::pmt_t message) { handle_message(message); });
    }

    std::string frame_tx_impl::settings_error(double sf, double bw) const
    {
      if (!(sf >= MIN_SF && sf <= MAX_SF) || sf != std::floor(sf))
        return "the spreading factor must be 5 to 12";
      if (!(bw >= 1 && bw <= m_samp_rate) || std::fmod(m_samp_rate, bw) != 0)
        return "the sample rate must be a multiple of the bandwidth";
      return "";
    }

    void frame_tx_impl::handle_message(pmt::pmt_t message)
    {
      frame next{{}, m_sf, m_bw, pmt::PMT_NIL, pmt::PMT_NIL};
      std::string error;
      if (pmt::is_symbol(message))
      {
        const std::string text = pmt::symbol_to_string(message);
        next.payload.assign(text.begin(), text.end());
      }
      else if (pmt::is_pair(message) && pmt::is_u8vector(pmt::cdr(message)))
      {
        next.payload = pmt::u8vector_elements(pmt::cdr(message));
        const pmt::pmt_t info = pmt::is_dict(pmt::car(message)) ? pmt::car(message) : pmt::make_dict();
        // NaN for anything but a number, so that all checks fail
        const auto number = [&](const char *key, double otherwise) {
          const pmt::pmt_t value = pmt::dict_ref(info, pmt::mp(key), pmt::PMT_NIL);
          const bool is_real = pmt::is_real(value) || pmt::is_integer(value) || pmt::is_uint64(value);
          return pmt::is_null(value) ? otherwise : is_real ? pmt::to_double(value) : NAN;
        };
        const double sf = number("sf", m_sf), bw = number("bw", m_bw), freq = number("center_freq", 0);
        error = settings_error(sf, bw);
        if (error.empty())
        {
          next.sf = sf;
          next.bw = bw;
        }
        if (!(freq >= 0 && std::isfinite(freq)))
          error = "center_freq must be a frequency in Hz";
        if (freq > 0)
          next.tx_freq = pmt::from_double(freq);
        if (!read_tx_time(info, next.tx_time))
          error = "tx_time has to be a tuple of whole seconds and the fraction of a second";
      }
      else
        error = "it has to be a PDU with bytes or a string";
      if (error.empty() && (next.payload.empty() || next.payload.size() > 255))
        error = "a frame has 1 to 255 bytes";
      // Nothing is sent at a wrong time or in a wrong way instead of an error.
      if (error.empty())
        m_queue.push_back(next);
      else
        d_logger->warn("message ignored: {:s}", error);
    }

    void frame_tx_impl::begin_frame(const frame &next, uint64_t offset)
    {
      const uint32_t n_bins = 1u << next.sf, os_factor = m_samp_rate / next.bw, length = n_bins * os_factor;
      if (next.sf != m_upchirp_sf || os_factor != m_os_factor)
      {
        m_upchirp_sf = next.sf;
        m_os_factor = os_factor;
        m_upchirp.resize(length);
        for (uint32_t n = 0; n < length; n++)
        {
          const double time = double(n) / os_factor; // the frequency goes from -bw / 2 to bw / 2
          m_upchirp[n] = std::polar(1.0, 2 * M_PI * std::fmod(time * (time / n_bins - 1) / 2, 1.0));
        }
      }

      m_chirps.assign(m_preamble_len, {0, false, length});
      for (const uint16_t value : sync_word_symbols(m_sync_word, next.sf))
        m_chirps.push_back({value, false, length});
      m_chirps.insert(m_chirps.end(), 2, {0, true, length});
      m_chirps.push_back({0, true, length / 4});
      m_chirps.insert(m_chirps.end(), fine_sync_symbols(next.sf, false), {1, false, length});
      const bool ldro = m_ldro_mode == AUTO ? auto_ldro(next.sf, next.bw) : m_ldro_mode;
      for (const uint32_t value : encode_frame(next.payload, next.sf, m_cr, m_has_crc, m_impl_head, ldro))
        m_chirps.push_back({value, false, length});
      m_chirp = m_position = 0;

      uint64_t n_samples = 0;
      for (const chirp &c : m_chirps)
        n_samples += c.length;
      add_item_tag(0, offset, pmt::mp("frame_len"), pmt::from_long(n_samples));
      if (!pmt::is_null(next.tx_freq))
        add_item_tag(0, offset, pmt::mp("tx_freq"), next.tx_freq);
      if (!pmt::is_null(next.tx_time))
        add_item_tag(0, offset, pmt::mp("tx_time"), next.tx_time);
    }

    void frame_tx_impl::write_chirp(gr_complex *out, const chirp &c, uint32_t start, uint32_t n) const
    {
      // A chirp with another value is the same one, but starts later in it, and with phase 0.
      const uint32_t length = m_upchirp.size(), shift = c.value * m_os_factor;
      const float re = m_upchirp[shift].real(), im = -m_upchirp[shift].imag();
      const float sign = c.down != m_invert_iq ? -1 : 1;
      for (uint32_t i = 0; i < n; i++)
      {
        const gr_complex &x = m_upchirp[(start + i + shift) % length];
        out[i] = gr_complex(x.real() * re - x.imag() * im, sign * (x.real() * im + x.imag() * re));
      }
    }

    int frame_tx_impl::work(int noutput_items, gr_vector_const_void_star &, gr_vector_void_star &output_items)
    {
      gr_complex *out = (gr_complex *)output_items[0];
      int n_out = 0;
      while (n_out < noutput_items)
      {
        if (m_chirp == m_chirps.size())
        {
          if (m_queue.empty())
            break;
          begin_frame(m_queue.front(), nitems_written(0) + n_out);
          m_queue.pop_front();
        }
        const chirp &c = m_chirps[m_chirp];
        const uint32_t n = std::min<uint32_t>(c.length - m_position, noutput_items - n_out);
        write_chirp(out + n_out, c, m_position, n);
        n_out += n;
        m_position += n;
        if (m_position == c.length)
        {
          m_position = 0;
          m_chirp++;
        }
      }
      return n_out;
    }

  } // namespace lora_sdr
} // namespace gr
