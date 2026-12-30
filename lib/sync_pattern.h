#ifndef INCLUDED_LORA_SDR_SYNC_PATTERN_H
#define INCLUDED_LORA_SDR_SYNC_PATTERN_H

#include <cstdint>
#include <deque>
#include <vector>

namespace gr {
  namespace lora_sdr {

    /**
     *  \brief  Finds the end of a preamble: upchirps, the two network identifiers and two downchirps.
     *
     *  Near the sensitivity limit, noise has the highest bin in some of these symbols. Deciding about one symbol after
     *  the other then loses count of them, or rejects the frame because of a single one. This class gets the power in all
     *  bins of all windows after the detection, and decides about the four symbols together: in the sum, one weak symbol
     *  doesn't matter. All of them still have to fit to the level of the upchirps, so that a strong frame with another
     *  sync word isn't accepted. A weak one has to be recognized afterwards.
     */
    class sync_pattern
    {
    public:
      /// Windows from the first network identifier to the one after the two downchirps, where the pattern is recognized
      static constexpr int LENGTH = 5;
      /// Windows kept. With more upchirps, the oldest ones are dropped.
      static constexpr int MAX_WINDOWS = LENGTH + 3;

      /**
       *  \brief  Set the number of bins and the symbols of the network identifiers. Stops the search.
       *
       *  \param  max_down_bin
       *          The downchirps are searched up to this distance from bin 0, or in all bins when it is 0
       *  \param  length
       *          LENGTH, or one less to recognize the pattern already in the window with the second downchirp
       */
      void configure(int n_bins, const std::vector<uint16_t> &net_ids, int max_down_bin = 0, int length = LENGTH);

      /**
       *  \brief  Start after the detection of a preamble
       *
       *  \param  upchirps
       *          Power in each bin of upchirps, with the peak at zero
       */
      void start(const std::vector<std::vector<float>> &upchirps);
      void stop() { m_active = false; }

      /// False when stopped, after the end of a preamble with another sync word, and when the upchirps have ended without a pattern
      bool is_active() const { return m_active; }

      /**
       *  \brief  Add the next window. Returns true when it is the last one of the pattern.
       *
       *  \param  up
       *          Power in each bin as an upchirp
       *  \param  down
       *          Power in each bin as a downchirp
       */
      bool add(const std::vector<float> &up, const std::vector<float> &down);

      int n_windows() const { return m_windows.size(); }
      int first_net_id() const { return n_windows() - m_length; } ///< its window, when add() returned true
      int down_bin() const { return m_down_bin; }               ///< bin of the downchirps, when add() returned true
      /// Sum of the powers of the four symbols in the last windows, relative to the minimum for a pattern
      float strength() const { return m_strength; }

    private:
      static constexpr double FALSE_RATE = 1e-3; ///< patterns found in noise, per window. Most of them don't get through the checks after this one.
      static constexpr float MIN_AMPLITUDE = 1.2f; ///< of each symbol, relative to the noise
      /// Each symbol also has at least this part of the amplitude of the upchirps, minus a margin for the noise
      static constexpr float LEVEL_FACTOR = 0.7f, LEVEL_MARGIN = 1.5f;

      /// The four symbols together have at least this many times the power of the bins around them. A strong signal on a neighbor
      /// channel gets through the filter for a part of the symbol only, so its peaks are wide.
      static constexpr float MIN_SHARPNESS = 2;

      /// The search ends after this many windows in a row without a clear upchirp, as after a false detection in noise. The
      /// pattern itself has LENGTH of them. The others are for upchirps disturbed by another signal.
      static constexpr int MAX_UNCLEAR_WINDOWS = LENGTH + 7;
      static constexpr float MIN_CLEAR_POWER = 4; ///< of a clear upchirp, relative to the noise in its window

      struct window
      {
        std::vector<float> up, down;  ///< power in each bin
        float noise_up, noise_down;   ///< mean power without the peak
      };
      bool m_active = false;
      int m_n_bins = 0;
      int m_length = LENGTH;
      int m_first_down_bin = 0, m_n_down_bins = 0; ///< where the downchirps are searched
      std::vector<uint16_t> m_net_ids;
      float m_min_sum = 0;          ///< lowest sum of the powers of the four symbols, relative to the noise
      float m_level = 0;            ///< mean power of the upchirps
      int m_n_unclear = 0;          ///< windows since the last clear upchirp
      std::deque<window> m_windows;
      std::deque<float> m_noise;    ///< noise in a bin, of the upchirps from start() and of m_windows
      int m_down_bin = 0;
      float m_strength = 0;

      /// Mean power without the highest bin and its neighbours
      float noise_power(const std::vector<float> &power) const;
      float power_at(const std::vector<float> &power, int bin) const { return power[(bin + m_n_bins) % m_n_bins]; } ///< from -m_n_bins on
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_SYNC_PATTERN_H */
