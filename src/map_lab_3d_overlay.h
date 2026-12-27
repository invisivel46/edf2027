// In-game Map Lab placement panel. The world behind it is the actual game render.
#pragma once
#include <rex/ui/imgui_dialog.h>
#include <rex/ui/imgui_drawer.h>
#include <imgui.h>
#include <algorithm>
#include <array>
#include <cstdio>
#include <filesystem>
#include <string>
#include "console/console.h"

namespace edf {
class MapLab3DOverlay final : public rex::ui::ImGuiDialog {
 public:
  MapLab3DOverlay(rex::ui::ImGuiDrawer* drawer, std::filesystem::path draft)
      : ImGuiDialog(drawer), draft_(std::move(draft)) {}
  void SetOpen(bool open) { open_ = open; }
  bool open() const { return open_; }

 protected:
  void OnDraw(ImGuiIO& io) override {
    if (!open_) return;
    constexpr std::array<const char*, 5> assets = {"rock", "tank", "soldier", "helicopter", "bike"};
    ImGui::SetNextWindowPos(ImVec2(io.DisplaySize.x - 20.0f, 20.0f), ImGuiCond_Always, ImVec2(1, 0));
    ImGui::SetNextWindowSize(ImVec2(std::min(340.0f, io.DisplaySize.x * 0.45f), 0), ImGuiCond_Always);
    ImGui::SetNextWindowBgAlpha(0.9f);
    ImGui::Begin("Map Lab 3D##editor", nullptr,
                 ImGuiWindowFlags_NoCollapse | ImGuiWindowFlags_AlwaysAutoResize |
                     ImGuiWindowFlags_NoSavedSettings);
    ImGui::TextWrapped("The city is rendered by EDF2027 with its game materials and lighting.");
    ImGui::TextWrapped("F3: move through the mission, then reopen this panel to place ahead of the camera.");
    ImGui::Separator();
    ImGui::Combo("Object", &asset_, assets.data(), static_cast<int>(assets.size()));
    ImGui::SliderFloat("Distance", &distance_, 2.0f, 100.0f, "%.0f m");
    const auto status = console::Service::Get().status();
    ImGui::BeginDisabled(!status.in_mission);
    if (ImGui::Button("Place in 3D view", ImVec2(-1, 38))) {
      char command[96];
      std::snprintf(command, sizeof(command), "placeview %s %.2f", assets[asset_], distance_);
      console::Service::Get().Submit(command, "map-lab-3d");
    }
    ImGui::EndDisabled();
    if (!status.in_mission) ImGui::TextDisabled("Start a mission to place objects.");
    std::vector<console::OutputLine> output;
    output_generation_ = console::Service::Get().CopyOutput(output_generation_, output, 20);
    for (const auto& line : output)
      if (line.text.find("placeview") != std::string::npos) feedback_ = line.text;
    if (!feedback_.empty()) ImGui::TextWrapped("%s", feedback_.c_str());
    ImGui::TextWrapped("Saved placements: %s", draft_.string().c_str());
    ImGui::End();
  }

 private:
  std::filesystem::path draft_;
  bool open_ = false;
  int asset_ = 0;
  float distance_ = 15.0f;
  uint64_t output_generation_ = 0;
  std::string feedback_;
};
}  // namespace edf
