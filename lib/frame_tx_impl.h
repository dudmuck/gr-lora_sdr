#ifndef INCLUDED_LORA_SDR_FRAME_TX_IMPL_H
#define INCLUDED_LORA_SDR_FRAME_TX_IMPL_H

#include <gnuradio/lora_sdr/frame_tx.h>
#include <deque>
#include <string>

namespace gr {
  namespace lora_sdr {

    class frame_tx_impl : public frame_tx
    {
     private:
      struct frame
      {
        std::vector<uint8_t> payload;
        uint8_t sf;
        uint32_t bw;
        pmt::pmt_t tx_freq, tx_time; ///< values of the tags, or nil
      };
      /// A chirp or a part of it
      struct chirp
      {
        uint32_t value;
        bool down;
        uint32_t length; ///< in samples
      };

      const uint32_t m_samp_rate;
      const uint8_t m_sf;
      const uint32_t m_bw;
      const uint8_t m_cr;
      const bool m_has_crc;
      const bool m_impl_head;
      const uint8_t m_ldro_mode;
      const std::vector<uint16_t> m_sync_word;
      const uint16_t m_preamble_len;
      const bool m_invert_iq;

      std::deque<frame> m_queue;
      std::vector<chirp> m_chirps;        ///< of the present frame
      size_t m_chirp;                     ///< the present one
      uint32_t m_position;                ///< next sample in it
      std::vector<gr_complex> m_upchirp;  ///< with the value 0
      uint32_t m_upchirp_sf, m_os_factor; ///< of m_upchirp

      std::string settings_error(double sf, double bw) const; ///< empty if they can be used
      void handle_message(pmt::pmt_t message);
      void begin_frame(const frame &next, uint64_t offset);
      void write_chirp(gr_complex *out, const chirp &c, uint32_t start, uint32_t n) const;

     public:
      frame_tx_impl(uint32_t samp_rate, uint8_t sf, uint32_t bw, uint8_t cr, bool has_crc, bool impl_head, uint8_t ldro_mode,
                    std::vector<uint16_t> sync_word, uint16_t preamble_len, bool invert_iq);

      int work(int noutput_items, gr_vector_const_void_star &input_items, gr_vector_void_star &output_items) override;
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_FRAME_TX_IMPL_H */
