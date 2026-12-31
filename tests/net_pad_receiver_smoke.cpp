#include "net_pad.h"

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <winsock2.h>
#include <ws2tcpip.h>

#include <array>
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <chrono>
#include <cstdint>
#include <thread>

int main() {
  constexpr auto token = "0123456789abcdef";
  WSADATA wsa{};
  assert(WSAStartup(MAKEWORD(2, 2), &wsa) == 0);
  SOCKET sender = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
  assert(sender != INVALID_SOCKET);
  SOCKET reservation = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
  assert(reservation != INVALID_SOCKET);
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  address.sin_port = 0;
  assert(bind(reservation, reinterpret_cast<sockaddr*>(&address), sizeof(address)) == 0);
  int address_size = sizeof(address);
  assert(getsockname(reservation, reinterpret_cast<sockaddr*>(&address), &address_size) == 0);
  const int port = ntohs(address.sin_port);
  closesocket(reservation);

  assert(!edf::net::LatestRemotePad(port, token));
  std::array<uint8_t, edf::net::kPacketBytes> packet{};
  packet[0] = 'E'; packet[1] = 'D'; packet[2] = 'F'; packet[3] = 'P';
  packet[4] = 1; packet[5] = 1;
  packet[8] = 1;
  packet[12] = 0xef; packet[13] = 0xcd; packet[14] = 0xab; packet[15] = 0x89;
  packet[16] = 0x67; packet[17] = 0x45; packet[18] = 0x23; packet[19] = 0x01;
  packet[20] = 0x00; packet[21] = 0x10;  // A button
  const auto send = [&] {
    return sendto(sender, reinterpret_cast<const char*>(packet.data()), int(packet.size()), 0,
                  reinterpret_cast<const sockaddr*>(&address), sizeof(address));
  };
  for (int attempt = 0; attempt < 30 && !edf::net::LatestRemotePad(port, token); ++attempt) {
    assert(send() == int(packet.size()));
    std::this_thread::sleep_for(std::chrono::milliseconds(20));
  }
  const auto latest = edf::net::LatestRemotePad(port, token);
  assert(latest && latest->sequence == 1 && latest->buttons == 0x1000);

  packet[8] = 0;  // stale sequence must not replace A
  packet[20] = 0;
  assert(send() == int(packet.size()));
  std::this_thread::sleep_for(std::chrono::milliseconds(50));
  assert(edf::net::LatestRemotePad(port, token)->sequence == 1);
  std::this_thread::sleep_for(std::chrono::milliseconds(550));
  assert(!edf::net::LatestRemotePad(port, token));
  packet[8] = 0;  // a restarted client begins its sequence at zero
  packet[20] = 0x00; packet[21] = 0x20;  // B button
  for (int attempt = 0; attempt < 30; ++attempt) {
    assert(send() == int(packet.size()));
    const auto resumed = edf::net::LatestRemotePad(port, token);
    if (resumed && resumed->sequence == 0) break;
    std::this_thread::sleep_for(std::chrono::milliseconds(20));
  }
  const auto resumed = edf::net::LatestRemotePad(port, token);
  assert(resumed && resumed->sequence == 0 && resumed->buttons == 0x2000);
  closesocket(sender);
  WSACleanup();
}
