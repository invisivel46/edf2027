#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include "lan_audio_system.h"
#include <rex/audio/audio_driver.h>
#include <rex/audio/conversion.h>
#include <rex/audio/downmix.h>
#include <rex/cvar.h>
#include <array>
#include <algorithm>
#include <cmath>
#include <memory>

REXCVAR_DECLARE(int32_t, edf_net_audio_port);
REXCVAR_DECLARE(bool, audio_mute);

namespace edf::net {
namespace {
constexpr size_t kSamples = 256;

// A separate, nonblocking localhost socket keeps network stalls off the audio worker.
class LanAudioDriver final : public rex::audio::AudioDriver {
 public:
  LanAudioDriver(rex::memory::Memory* memory, rex::audio::AudioDriver* inner, int port)
      : AudioDriver(memory), inner_(inner) {
    if (WSAStartup(MAKEWORD(2, 2), &wsa_) != 0) return;
    started_ = true;
    socket_ = ::socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (socket_ == INVALID_SOCKET) return;
    u_long nonblocking = 1;
    if (ioctlsocket(socket_, FIONBIO, &nonblocking) != 0) return;
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(static_cast<u_short>(port));
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (::connect(socket_, reinterpret_cast<sockaddr*>(&address), sizeof(address)) == 0)
      ready_ = true;
  }

  ~LanAudioDriver() override {
    if (socket_ != INVALID_SOCKET) closesocket(socket_);
    if (started_) WSACleanup();
  }

  rex::audio::AudioDriver* inner() const { return inner_; }

  void SubmitFrame(uint32_t samples_ptr) override {
    inner_->SubmitFrame(samples_ptr);
    if (!ready_) return;
    std::array<uint8_t, 4 + kSamples * 2 * sizeof(int16_t)> packet{};
    const uint32_t sequence = sequence_++;
    for (int i = 0; i < 4; ++i) packet[i] = static_cast<uint8_t>(sequence >> (i * 8));
    if (!REXCVAR_GET(audio_mute)) {
      std::array<float, kSamples * 2> stereo{};
      const auto* source = memory_->TranslateVirtual<float*>(samples_ptr);
      rex::audio::conversion::sequential_6_BE_to_interleaved_2_LE(
          stereo.data(), source, kSamples, rex::audio::GetStereoFold(),
          rex::audio::GetOutputGain());
      for (size_t i = 0; i < stereo.size(); ++i) {
        const auto value = static_cast<int16_t>(std::lrint(
            std::clamp(stereo[i], -1.0f, 1.0f) * 32767.0f));
        packet[4 + 2 * i] = static_cast<uint8_t>(value);
        packet[5 + 2 * i] = static_cast<uint8_t>(value >> 8);
      }
    }
    ::send(socket_, reinterpret_cast<const char*>(packet.data()),
           static_cast<int>(packet.size()), 0);
  }

 private:
  rex::audio::AudioDriver* inner_;
  WSADATA wsa_{};
  SOCKET socket_ = INVALID_SOCKET;
  bool started_ = false;
  bool ready_ = false;
  uint32_t sequence_ = 0;
};
}  // namespace

LanAudioSystem::LanAudioSystem(rex::runtime::FunctionDispatcher* dispatcher)
    : SDLAudioSystem(dispatcher) {}

std::unique_ptr<rex::audio::AudioSystem> LanAudioSystem::Create(
    rex::runtime::FunctionDispatcher* dispatcher) {
  return std::make_unique<LanAudioSystem>(dispatcher);
}

rex::X_STATUS LanAudioSystem::CreateDriver(size_t index, rex::thread::Semaphore* semaphore,
                                      rex::audio::AudioDriver** out_driver) {
  const auto result = SDLAudioSystem::CreateDriver(index, semaphore, out_driver);
  if (result == 0 && index == 0 && REXCVAR_GET(edf_net_audio_port) > 0)
    *out_driver = new LanAudioDriver(memory(), *out_driver, REXCVAR_GET(edf_net_audio_port));
  return result;
}

void LanAudioSystem::DestroyDriver(rex::audio::AudioDriver* driver) {
  if (auto* wrapper = dynamic_cast<LanAudioDriver*>(driver)) {
    auto* inner = wrapper->inner();
    delete wrapper;
    SDLAudioSystem::DestroyDriver(inner);
  } else {
    SDLAudioSystem::DestroyDriver(driver);
  }
}
}  // namespace edf::net
