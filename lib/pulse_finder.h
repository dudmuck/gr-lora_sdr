#ifndef INCLUDED_LORA_SDR_PULSE_FINDER_H
#define INCLUDED_LORA_SDR_PULSE_FINDER_H

#include <gnuradio/gr_complex.h>
#include <utility>
#include <vector>

namespace gr {
  namespace lora_sdr {

    /**
     *  \brief  Finds pulses in a window with the length of a symbol, to set them to zero.
     *
     *  A strong signal on the next channel sends a short pulse in here whenever its frequency jumps back at the end of a
     *  chirp. No channel filter can remove it. At SF5, it lasts for a fifth of a symbol and can be stronger than the rest.
     *  Without this part, the symbol is only a bit weaker. A LoRa signal itself always has the same power, so none of it
     *  is taken for a pulse, unless it is in less than half of the window.
     */
    class pulse_finder
    {
    public:
      /// A pulse has a sample with this multiple of the median power. With a lower limit, there is one in noise too often:
      /// 8 costs 0.1 dB of sensitivity, and 12 about 0.02 dB.
      static constexpr float MIN_PEAK = 12;
      /// From there on, it goes as far as the power is above this multiple. With MIN_PEAK alone, only some samples of a
      /// longer signal can be above the limit: those where the wanted signal adds to it. In the rest, they cancel each other.
      static constexpr float MIN_POWER = 4;

      /**
       *  \brief  Returns the first sample of each pulse and the one after its end. Valid until the next call.
       *
       *  \param  window
       *          Samples of one symbol
       *  \param  n_samples
       *          Number of samples
       *  \param  os_factor
       *          Samples per chip
       */
      const std::vector<std::pair<int, int>> &find(const gr_complex *window, int n_samples, int os_factor = 1);

    private:
      static constexpr int N_MEDIAN = 256; ///< samples for the median in longer windows, about

      std::vector<float> m_power;
      std::vector<float> m_sorted;
      std::vector<std::pair<int, int>> m_pulses;
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_PULSE_FINDER_H */
