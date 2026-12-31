#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include "net_pad.h"
#include <rex/logging.h>
#include <array>
#include <chrono>
#include <mutex>
#include <thread>
#include <atomic>
#include <string>

namespace edf::net {
namespace {
class Receiver {
 public:
  ~Receiver() {
    stop_ = true;
    if (worker_.joinable()) worker_.join();
  }

  std::optional<PadPacket> Latest(int port, std::string_view token_hex) {
    if (port <= 0 || port > 65535) return std::nullopt;
    std::call_once(start_, [&] {
      const auto token = ParseToken(token_hex);
      if (!token) {
        REXLOG_ERROR("LAN pad: edf_net_pad_token must be 16 nonzero hex digits");
        return;
      }
      token_ = *token;
      worker_ = std::thread([this, port] { Run(port); });
    });
    std::lock_guard lock(mutex_);
    if (!latest_ || std::chrono::steady_clock::now() - received_ > std::chrono::milliseconds(500))
      return std::nullopt;
    return latest_;
  }

 private:
  void Run(int port) {
    WSADATA wsa{};
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
      REXLOG_ERROR("LAN pad: WSAStartup failed");
      return;
    }
    const SOCKET socket = ::socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (socket == INVALID_SOCKET) {
      REXLOG_ERROR("LAN pad: socket creation failed ({})", WSAGetLastError());
      WSACleanup();
      return;
    }
    DWORD timeout = 100;
    setsockopt(socket, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char*>(&timeout), sizeof(timeout));
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_ANY);
    char host[32]{};
    const DWORD length = GetEnvironmentVariableA("EDF_PAD_BIND", host, sizeof(host));
    if (length && (length >= sizeof(host) || InetPtonA(AF_INET, host, &address.sin_addr) != 1)) {
      REXLOG_ERROR("Invalid controller interface address");
      closesocket(socket);
      WSACleanup();
      return;
    }
    address.sin_port = htons(uint16_t(port));
    if (bind(socket, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) == SOCKET_ERROR) {
      REXLOG_ERROR("LAN pad: cannot bind UDP port {} ({})", port, WSAGetLastError());
      closesocket(socket);
      WSACleanup();
      return;
    }
    REXLOG_INFO("LAN pad: listening for player 2 on UDP port {}", port);
    std::array<uint8_t, 64> buffer{};
    bool have_sequence = false;
    uint32_t sequence = 0;
    std::chrono::steady_clock::time_point last_valid{};
    while (!stop_) {
      const int count = recv(socket, reinterpret_cast<char*>(buffer.data()), int(buffer.size()), 0);
      if (count == SOCKET_ERROR) continue;
      const auto packet = DecodePacket(std::span(buffer.data(), size_t(count)), token_);
      if (!packet) continue;
      const auto now = std::chrono::steady_clock::now();
      // A restarted guest begins at sequence zero. Once the old stream has
      // expired, let a fresh authenticated stream establish its own sequence.
      if (have_sequence && now - last_valid > std::chrono::milliseconds(500)) have_sequence = false;
      if (have_sequence && !IsNewerSequence(packet->sequence, sequence)) continue;
      if (!have_sequence) REXLOG_INFO("LAN pad: player 2 connected");
      have_sequence = true;
      sequence = packet->sequence;
      last_valid = now;
      {
        std::lock_guard lock(mutex_);
        latest_ = *packet;
        received_ = now;
      }
    }
    closesocket(socket);
    WSACleanup();
  }

  std::once_flag start_;
  std::thread worker_;
  std::atomic<bool> stop_{false};
  std::mutex mutex_;
  std::optional<PadPacket> latest_;
  std::chrono::steady_clock::time_point received_{};
  uint64_t token_ = 0;
};

Receiver& GetReceiver() {
  static Receiver receiver;
  return receiver;
}
}  // namespace

std::optional<PadPacket> LatestRemotePad(int port, std::string_view token_hex) {
  return GetReceiver().Latest(port, token_hex);
}
}  // namespace edf::net
