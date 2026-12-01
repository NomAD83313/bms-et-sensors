#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>

enum class RailState : uint8_t { Unknown, Stop, Left, Right };

class RailMotion {
public:
    void sample(float raw_mg, int64_t time_ms)
    {
        const int64_t delta_ms = time_ms - last_ms_;
        last_ms_ = time_ms;
        if (delta_ms <= 0 || delta_ms > 100) {
            *this = RailMotion{};
            last_ms_ = time_ms;
        }
        if (!calibrated_) {
            if (!calibration_samples_ || std::abs(raw_mg - bias_) > 20) {
                bias_ = raw_mg;
                calibration_samples_ = 0;
            }
            bias_ += (raw_mg - bias_) / ++calibration_samples_;
            if (calibration_samples_ >= 100) {
                calibrated_ = true;
                state = RailState::Stop;
                transition_ms = time_ms;
            }
            return;
        }

        filtered_ += (raw_mg - bias_ - filtered_) * 0.4f;
        const float acceleration = std::abs(filtered_) >= 12 ? filtered_ : 0;
        const float dt = delta_ms * 0.001f;
        const int sign = state == RailState::Right ? 1 : state == RailState::Left ? -1 : 0;
        if (sign == 0 && acceleration == 0) {
            bias_ += (raw_mg - bias_) * 0.005f;
            velocity_ *= 0.8f;
        } else {
            velocity_ += acceleration * dt;
        }

        const float filtered_mg = bias_ + filtered_;
        RailState next = state;
        bool quiet = false;
        if (velocity_ >= 5 && sign <= 0) {
            next = RailState::Right;
        } else if (velocity_ <= -5 && sign >= 0) {
            next = RailState::Left;
        }
        if (sign != 0) {
            peak_ = std::max(peak_, std::abs(velocity_));
            braking_impulse_ = std::max(0.0f, braking_impulse_ - acceleration * sign * dt);
            if (std::abs(filtered_mg - quiet_reference_mg_) > kQuietBandMg) {
                quiet_reference_mg_ = filtered_mg;
                quiet_since_ms_ = time_ms;
            }
            quiet = time_ms - quiet_since_ms_ >= kQuietTimeoutMs;
            const bool direction_expired = time_ms - transition_ms >= kMaxDirectionAgeMs;
            const bool braked = braking_impulse_ >= std::max(2.0f, peak_ * 0.4f);
            if (braked && acceleration == 0 &&
                std::abs(velocity_) <= std::max(2.0f, peak_ * 0.25f)) {
                next = RailState::Stop;
            } else if (quiet || direction_expired) {
                // Small impulses can keep interrupting the quiet timer.
                // A short rail move must still lose its stale direction.
                next = RailState::Unknown;
            }
        }

        if (next != candidate_) {
            candidate_ = next;
            candidate_ms_ = time_ms;
        }
        const int dwell_ms = next == RailState::Stop ? 120 : 30;
        const bool confidence_lost = next == RailState::Unknown && sign != 0;
        if (next != state && (confidence_lost || time_ms - candidate_ms_ >= dwell_ms)) {
            state = next;
            transition_ms = candidate_ms_;
            peak_ = std::abs(velocity_);
            braking_impulse_ = 0;
            if (state == RailState::Stop || confidence_lost) {
                velocity_ = 0;
                if (confidence_lost) {
                    if (quiet) {
                        bias_ = filtered_mg;
                    }
                    filtered_ = 0;
                }
            } else if (sign == 0) {
                quiet_reference_mg_ = filtered_mg;
                quiet_since_ms_ = time_ms;
            }
        }
    }

    RailState state = RailState::Unknown;
    int64_t transition_ms = 0;

private:
    static constexpr float kQuietBandMg = 12.0f;
    static constexpr int64_t kQuietTimeoutMs = 2000;
    static constexpr int64_t kMaxDirectionAgeMs = 3000;
    float bias_ = 0;
    float filtered_ = 0;
    float velocity_ = 0;
    float peak_ = 0;
    float quiet_reference_mg_ = 0;
    unsigned calibration_samples_ = 0;
    float braking_impulse_ = 0;
    bool calibrated_ = false;
    int64_t last_ms_ = 0;
    int64_t candidate_ms_ = 0;
    int64_t quiet_since_ms_ = 0;
    RailState candidate_ = RailState::Unknown;
};
