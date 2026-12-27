#pragma once

#include <rex/audio/sdl/sdl_audio_system.h>

namespace edf::net {

class LanAudioSystem final : public rex::audio::sdl::SDLAudioSystem {
 public:
  explicit LanAudioSystem(rex::runtime::FunctionDispatcher* dispatcher);
  static std::unique_ptr<rex::audio::AudioSystem> Create(
      rex::runtime::FunctionDispatcher* dispatcher);
  rex::X_STATUS CreateDriver(size_t index, rex::thread::Semaphore* semaphore,
                        rex::audio::AudioDriver** out_driver) override;
  void DestroyDriver(rex::audio::AudioDriver* driver) override;
};

}  // namespace edf::net
