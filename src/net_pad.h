// Receives LAN player-2 input without blocking the guest input hook.
#pragma once

#include <cstdint>
#include <optional>
#include <string_view>
#include "net_pad_logic.h"

namespace edf::net {

// Starts on first call. A zero port disables the receiver. Changing port or
// token requires restarting EDF2027.
std::optional<PadPacket> LatestRemotePad(int port, std::string_view token_hex);

}  // namespace edf::net
