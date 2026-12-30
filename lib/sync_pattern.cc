#include "sync_pattern.h"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <limits>

namespace gr {
    namespace lora_sdr {

        void sync_pattern::configure(int n_bins, const std::vector<uint16_t> &net_ids, int max_down_bin, int length) {
            m_n_bins = n_bins;
            m_length = length;
            m_first_down_bin = -max_down_bin;
            m_n_down_bins = max_down_bin > 0 ? 2 * max_down_bin + 1 : n_bins;
            m_net_ids = net_ids;
            stop();

            // The sum of the noise in four symbols exceeds x with the probability exp(-x) * (1 + x + x^2/2 + x^3/6). The
            // downchirps can be in any bin.
            double low = 4, high = 100;
            for (int i = 0; i < 40; i++) {
                const double x = (low + high) / 2;
                (n_bins * std::exp(-x) * (1 + x + x * x / 2 + x * x * x / 6) > FALSE_RATE ? low : high) = x;
            }
            m_min_sum = high;
        }

        void sync_pattern::start(const std::vector<std::vector<float>> &upchirps) {
            m_windows.clear();
            m_noise.clear();
            m_level = 0;
            m_n_unclear = 0;
            for (const std::vector<float> &power : upchirps) {
                m_noise.push_back(noise_power(power));
                m_level += std::max({power_at(power, -1), power[0], power[1]}) / upchirps.size();
            }
            m_active = true;
        }

        bool sync_pattern::add(const std::vector<float> &up, const std::vector<float> &down) {
            m_strength = 0;
            if (n_windows() == MAX_WINDOWS) {
                m_windows.pop_front();
                m_noise.pop_front();
            }
            m_windows.push_back({up, down, noise_power(up), noise_power(down)});
            // An upchirp has its power in all bins as a downchirp, and the other way round
            m_noise.push_back(std::min(m_windows.back().noise_up, m_windows.back().noise_down));

            // Noise often passes the check of the level below, when the upchirps are weak, too
            const bool is_clear = std::max({power_at(up, -1), up[0], up[1]}) > MIN_CLEAR_POWER * m_windows.back().noise_up;
            m_n_unclear = is_clear ? 0 : m_n_unclear + 1;
            if (m_n_unclear >= MAX_UNCLEAR_WINDOWS) {
                stop();
                return false;
            }

            const int first = first_net_id();
            if (first < 0)
                return false;

            // Amplitudes are relative to the noise from here on. Without any, 60 dB below the upchirps are enough.
            std::vector<float> sorted(m_noise.begin(), m_noise.end());
            std::nth_element(sorted.begin(), sorted.begin() + sorted.size() / 2, sorted.end());
            const float usual_noise = std::max({sorted[sorted.size() / 2], 1e-6f * m_level, std::numeric_limits<float>::min()});
            const auto amplitude = [&](float power) { return std::sqrt(power / usual_noise); };
            // The margin allows for more than three times the standard deviation of a weak symbol
            const float min_amplitude = std::max(MIN_AMPLITUDE, LEVEL_FACTOR * amplitude(m_level) - LEVEL_MARGIN);

            // The pattern is right after upchirps. Later, the symbols of the payload could look like it.
            const auto is_upchirp = [&](int i) {
                if (i < 0) // from the detection
                    return true;
                const std::vector<float> &power = m_windows[i].up;
                return amplitude(std::max({power_at(power, -1), power[0], power[1]})) >= min_amplitude;
            };
            if (!is_upchirp(first - 1) && !is_upchirp(first - 2)) {
                bool any = false;
                for (int i = first; i < n_windows(); i++)
                    any |= is_upchirp(i);
                m_active = any;
                return false;
            }

            // The powers of the four symbols, relative to the noise in the same symbol when it is higher than usual. They are
            // limited, so that two or three strong symbols aren't enough.
            const float limit = 1.5f * m_min_sum / 4;
            float noise[4];
            for (int i = 0; i < 4; i++)
                noise[i] = std::max(usual_noise, i < 2 ? m_windows[first + i].noise_up : m_windows[first + i].noise_down);
            // Step from the bins a and b of two symbols, the same for both, with the highest sum
            const auto best_step = [&](int symbol, const std::vector<float> &power_a, const std::vector<float> &power_b, int a, int b,
                                       int n_steps, float &sum) {
                float best = -1;
                int best_i = 0;
                for (int i = 0; i < n_steps; i++) {
                    const float x = power_at(power_a, a + i) / noise[symbol], y = power_at(power_b, b + i) / noise[symbol + 1];
                    const float limited = std::min(x, limit) + std::min(y, limit);
                    const float value = limited + 1e-3f * (x + y); // to choose among those at the limit
                    if (value > best) {
                        best = value;
                        best_i = i;
                        sum = limited;
                    }
                }
                return best_i;
            };
            const window &id_1 = m_windows[first], &id_2 = m_windows[first + 1];
            const window &down_1 = m_windows[first + 2], &down_2 = m_windows[first + 3];
            float id_sum = 0, down_sum = 0;
            const int offset = best_step(0, id_1.up, id_2.up, m_net_ids[0] - 1, m_net_ids[1] - 1, 3, id_sum) - 1;
            m_down_bin = m_first_down_bin + best_step(2, down_1.down, down_2.down, m_first_down_bin, m_first_down_bin, m_n_down_bins, down_sum);
            m_strength = (id_sum + down_sum) / m_min_sum;
            if (id_sum + down_sum < m_min_sum)
                return false;

            // The powers around the peaks, without the bins that also get power when the peak is between two of them
            float peak = 0, around = 0;
            for (int i = 0; i < 4; i++) {
                const std::vector<float> &power = i < 2 ? m_windows[first + i].up : m_windows[first + i].down;
                const int bin = i < 2 ? m_net_ids[i] + offset : m_down_bin;
                peak += power_at(power, bin) / noise[i];
                for (int distance : {-3, -2, 2, 3})
                    around += power_at(power, bin + distance) / noise[i] / 4;
            }
            if (peak < MIN_SHARPNESS * around)
                return false;

            const float down_amplitude = std::sqrt(std::min(power_at(down_1.down, m_down_bin) / noise[2], power_at(down_2.down, m_down_bin) / noise[3]));
            bool is_right = down_amplitude >= min_amplitude;
            for (int i = 0; i < 2; i++) {
                const float expected = power_at(m_windows[first + i].up, m_net_ids[i] + offset);
                is_right &= std::sqrt(expected / noise[i]) >= min_amplitude;
            }
            // Clear downchirps after other network identifiers are the end of this preamble
            if (!is_right && down_sum > m_min_sum / 2 && down_amplitude >= std::max(min_amplitude, LEVEL_MARGIN))
                stop();
            return is_right;
        }

        float sync_pattern::noise_power(const std::vector<float> &power) const {
            const int peak = std::max_element(power.begin(), power.end()) - power.begin();
            float sum = 0;
            for (int i = 2; i < m_n_bins - 1; i++)
                sum += power[(peak + i) % m_n_bins];
            return sum / (m_n_bins - 3);
        }

    } /* namespace lora_sdr */
} /* namespace gr */
