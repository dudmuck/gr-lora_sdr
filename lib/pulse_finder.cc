#ifdef HAVE_CONFIG_H
#include "config.h"
#endif

#include "pulse_finder.h"

#include <volk/volk.h>
#include <algorithm>

namespace gr {
    namespace lora_sdr {

        const std::vector<std::pair<int, int>> &pulse_finder::find(const gr_complex *window, int n_samples, int os_factor)
        {
            m_pulses.clear();
            m_power.resize(n_samples);
            volk_32fc_magnitude_squared_32f(&m_power[0], window, n_samples);
            uint32_t highest;
            volk_32f_index_max_32u(&highest, &m_power[0], n_samples);

            // Sorting takes the most time. It isn't needed when the median is high enough for the highest sample.
            const int step = os_factor * std::max(1, n_samples / os_factor / N_MEDIAN);
            const float enough = m_power[highest] / MIN_PEAK;
            m_sorted.clear();
            int n_enough = 0;
            for (int i = 0; i < n_samples; i += step)
            {
                m_sorted.push_back(m_power[i]);
                n_enough += m_power[i] >= enough;
            }
            if (2 * n_enough > (int)m_sorted.size())
                return m_pulses;
            const auto middle = m_sorted.begin() + m_sorted.size() / 2;
            std::nth_element(m_sorted.begin(), middle, m_sorted.end());
            const float median = *middle;

            for (int i = 0; i < n_samples; i++)
            {
                if (m_power[i] <= MIN_PEAK * median)
                    continue;
                int first = i, end = i + 1;
                while (first > 0 && m_power[first - 1] > MIN_POWER * median)
                    first--;
                while (end < n_samples && m_power[end] > MIN_POWER * median)
                    end++;
                m_pulses.emplace_back(first, end);
                i = end;
            }
            return m_pulses;
        }

    } /* namespace lora_sdr */
} /* namespace gr */
