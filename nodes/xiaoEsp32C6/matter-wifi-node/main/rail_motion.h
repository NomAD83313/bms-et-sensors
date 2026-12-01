#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>

enum class RailState : uint8_t { Unknown, Stop, Left, Right };

// Rail direction from a single accelerometer. The sign of the integrated
// rail-axis acceleration during the first 300 ms after a start gives the
// direction; vibration then confirms that the carriage keeps moving, and its
// absence for 200 ms means a stop. Braking alone does not change the
// direction; an opposing push that carries the speed estimate well past zero
// while vibration continues is a reversal without a stop.
class RailMotion {
public:
    explicit RailMotion(unsigned rail_axis) : rail_axis_(rail_axis) {}

    void sample(const float (&acceleration_mg)[3], int64_t time_ms)
    {
        const int64_t delta_ms = time_ms - last_ms_;
        if (!primed_ || delta_ms <= 0 || delta_ms > kMaxGapMs) {
            prime(acceleration_mg, time_ms);
            return;
        }
        last_ms_ = time_ms;

        // Sample-to-sample change of the full vector: rolling vibration is
        // broadband, while tilt and gravity are static. Vibration needs most
        // samples to jump, so a single step from a tilt or knock does not count.
        float step_energy = 0;
        for (unsigned axis = 0; axis < 3; ++axis) {
            const float step = acceleration_mg[axis] - previous_mg_[axis];
            step_energy += step * step;
            previous_mg_[axis] = acceleration_mg[axis];
        }
        vibration_energy_ += (step_energy - vibration_energy_) * kVibrationAlpha;
        const float jump = step_energy >= kVibrationMg * kVibrationMg ? 1.0f : 0.0f;
        // Rise slowly to ignore noise bursts, fall fast to report stops early.
        jump_share_ += (jump - jump_share_) * (jump > jump_share_ ? kShareRiseAlpha : kShareFallAlpha);
        const bool vibrating = jump_share_ >= kVibratingShare;
        if (vibrating) {
            last_vibration_ms_ = time_ms;
        }

        const float rail_mg = acceleration_mg[rail_axis_];
        rail_fast_mg_ += (rail_mg - rail_fast_mg_) * kFastAlpha;
        rail_slow_mg_ += (rail_mg - rail_slow_mg_) * kSlowAlpha;
        if (vibrating || (quiet_samples_ && std::abs(rail_mg - quiet_mean_mg_) > kStableBandMg)) {
            quiet_samples_ = 0;
        }
        quiet_mean_mg_ = quiet_samples_ ? quiet_mean_mg_ + (rail_mg - quiet_mean_mg_) / (quiet_samples_ + 1) : rail_mg;
        ++quiet_samples_;

        switch (phase_) {
        case Phase::Calibrating:
            if (quiet_samples_ >= kCalibrationSamples) {
                bias_mg_ = quiet_mean_mg_;
                enter(Phase::Rest, RailState::Stop, time_ms);
            }
            break;
        case Phase::Rest:
            if (vibrating || std::abs(rail_fast_mg_ - bias_mg_) >= kStartMg) {
                phase_ = Phase::Detecting;
                start_ms_ = time_ms;
                velocity_ = 0;
                vibration_ms_ = 0;
            } else {
                bias_mg_ += (rail_mg - bias_mg_) * kBiasAlpha;
            }
            break;
        case Phase::Detecting:
            velocity_ += (rail_fast_mg_ - bias_mg_) * delta_ms * 0.001f;
            if (vibrating) {
                vibration_ms_ += delta_ms;
            }
            if (time_ms - start_ms_ >= kDirectionWindowMs) {
                const bool vibrated = vibration_ms_ >= kMinStartVibrationMs;
                if (vibrated && std::abs(velocity_) >= kMinDirectionVelocity) {
                    enter(Phase::Moving, velocity_ > 0 ? RailState::Right : RailState::Left, start_ms_);
                    arm_reversal(true, time_ms);
                } else if (vibrated && resume_state_ != RailState::Unknown && start_ms_ <= resume_until_ms_) {
                    // The quick stop was only a lull in the vibration, and a
                    // lull in steady motion carries no acceleration to sum.
                    enter(Phase::Moving, resume_state_, start_ms_);
                    // The speed is unknown here, so braking could pass for a reversal.
                    arm_reversal(false, time_ms);
                } else {
                    if (vibration_ms_ == 0) {
                        // A shift without vibration is tilt, not motion.
                        bias_mg_ = rail_slow_mg_;
                    }
                    phase_ = Phase::Rest;
                }
            }
            break;
        case Phase::Moving: {
            // Gated integration: steady motion adds nothing, so small bias
            // errors do not drift the speed estimate during long runs.
            const int sign = state == RailState::Right ? 1 : -1;
            const float deviation = rail_fast_mg_ - bias_mg_;
            const float acceleration = std::abs(deviation) >= kMotionGateMg ? deviation : 0;
            const float previous_velocity = velocity_;
            velocity_ += acceleration * delta_ms * 0.001f;
            peak_ = std::max(peak_, velocity_ * sign);
            if (previous_velocity * sign > 0 && velocity_ * sign <= 0) {
                zero_crossing_ms_ = time_ms;
            }
            if (acceleration * sign < 0) {
                last_opposing_ms_ = time_ms;
            }
            const bool past_zero =
                -velocity_ * sign >= std::max(kMinDirectionVelocity, peak_ * kReversalShare);
            if (!past_zero || peak_ < kFastReversalPeak) {
                fast_reversal_since_ms_ = time_ms;
            }
            // Vigorous motion: the next push follows at once, so waiting for
            // the opposing push to end would miss back-and-forth movement.
            const bool fast_reversal = time_ms - fast_reversal_since_ms_ >= kFastReversalMs;
            // Gentle motion: confirm only after the push ends with the
            // carriage still vibrating, since gated integration can lose a
            // slow start and make a plain stop overshoot.
            const bool settled_reversal = time_ms - last_opposing_ms_ >= kReversalConfirmMs;
            if (time_ms - last_vibration_ms_ >= kStopQuietMs) {
                // Recalibrate at every stop to follow tilt and drift.
                bias_mg_ = quiet_samples_ >= kMinStopSamples ? quiet_mean_mg_ : rail_slow_mg_;
                resume_state_ = state;
                resume_until_ms_ = time_ms + kResumeMs;
                enter(Phase::Rest, RailState::Stop, last_vibration_ms_);
            } else if (reversal_armed_ && vibrating && past_zero && (fast_reversal || settled_reversal)) {
                // Braking ends in a stop and the vibration fades. Here the
                // opposing push went well past zero speed while the carriage
                // kept vibrating, so it reversed without stopping.
                enter(Phase::Moving, sign > 0 ? RailState::Left : RailState::Right, zero_crossing_ms_);
                arm_reversal(true, time_ms);
            }
            break;
        }
        }
    }

    float vibration_mg() const { return std::sqrt(vibration_energy_); }

    RailState state = RailState::Unknown;
    int64_t transition_ms = 0;

private:
    enum class Phase : uint8_t { Calibrating, Rest, Detecting, Moving };

    static constexpr int64_t kMaxGapMs = 100;
    static constexpr float kVibrationAlpha = 0.1f;
    static constexpr float kVibrationMg = 6.0f;
    static constexpr float kShareRiseAlpha = 0.1f;
    static constexpr float kShareFallAlpha = 0.25f;
    static constexpr float kVibratingShare = 0.5f;
    static constexpr float kFastAlpha = 0.4f;
    static constexpr float kSlowAlpha = 0.05f;
    static constexpr float kBiasAlpha = 0.01f;
    static constexpr float kStableBandMg = 20.0f;
    static constexpr float kStartMg = 15.0f;
    static constexpr unsigned kCalibrationSamples = 100;
    static constexpr unsigned kMinStopSamples = 15;
    static constexpr int64_t kDirectionWindowMs = 300;
    static constexpr int64_t kMinStartVibrationMs = 100;
    static constexpr float kMinDirectionVelocity = 2.0f;
    static constexpr int64_t kStopQuietMs = 200;
    static constexpr int64_t kResumeMs = 1000;
    static constexpr float kMotionGateMg = 12.0f;
    static constexpr float kReversalShare = 0.5f;
    static constexpr int64_t kReversalConfirmMs = 300;
    static constexpr float kFastReversalPeak = 25.0f;
    static constexpr int64_t kFastReversalMs = 50;

    void prime(const float (&acceleration_mg)[3], int64_t time_ms)
    {
        *this = RailMotion{rail_axis_};
        primed_ = true;
        last_ms_ = time_ms;
        last_vibration_ms_ = time_ms;
        std::copy(acceleration_mg, acceleration_mg + 3, previous_mg_);
        rail_fast_mg_ = rail_slow_mg_ = acceleration_mg[rail_axis_];
    }

    void arm_reversal(bool armed, int64_t time_ms)
    {
        reversal_armed_ = armed;
        peak_ = std::abs(velocity_);
        zero_crossing_ms_ = time_ms;
        last_opposing_ms_ = time_ms;
        fast_reversal_since_ms_ = time_ms;
    }

    void enter(Phase phase, RailState next, int64_t at_ms)
    {
        phase_ = phase;
        if (phase == Phase::Moving) {
            resume_state_ = RailState::Unknown;
        }
        if (state != next) {
            state = next;
            transition_ms = at_ms;
        }
    }

    unsigned rail_axis_;
    Phase phase_ = Phase::Calibrating;
    bool primed_ = false;
    float previous_mg_[3] = {};
    float vibration_energy_ = 0;
    float jump_share_ = 0;
    float rail_fast_mg_ = 0;
    float rail_slow_mg_ = 0;
    float quiet_mean_mg_ = 0;
    unsigned quiet_samples_ = 0;
    float bias_mg_ = 0;
    float velocity_ = 0;
    int64_t last_ms_ = 0;
    int64_t last_vibration_ms_ = 0;
    int64_t start_ms_ = 0;
    int64_t vibration_ms_ = 0;
    RailState resume_state_ = RailState::Unknown;
    bool reversal_armed_ = false;
    float peak_ = 0;
    int64_t zero_crossing_ms_ = 0;
    int64_t last_opposing_ms_ = 0;
    int64_t fast_reversal_since_ms_ = 0;
    int64_t resume_until_ms_ = 0;
};
