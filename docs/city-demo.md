# City Ambush demo

This demo clears four small Map01 street props at the first wave's intersection,
places three car models with collision resources across the east approach as an editable roadblock,
adds four timed enemy waves and a red-ant trap triggered when the player enters
the cleared intersection,
and places a tank and allied soldier after the waves
for Mission 1 (`M202`). It uses the extracted game's own map assets and writes all
outputs to new folders. The original extraction is left intact.
The waves use wider formations than the default five-unit spacing: ants use
10–12 units, spiders 15, UFOs 25, and the red-ant trap 10.

```powershell
python tools/make_city_demo.py "E:/path/to/extracted/Map01/Map01.xMap" out/city-demo-001
python tools/mods.py stage "E:/path/to/extracted" out/city-demo-001 E:/edf2027-city-stage city-ambush
```

Open `out/city-demo-001/city-ambush.json` in Map Lab to adjust the cleared props,
roadblock cars, or waves. Rebuild into a **new** mod folder after editing. The generated mod is
`out/city-demo-001/city-ambush`, with a patched `assets/Map01/Map01.xMap`, a
`scripts/mission.cfg`, two `scripts/menu/` actions, and `mod.json`. The mod
loader can stage and launch it. The F1 **Map Lab** page shows **Extra ant wave**
and **Call allied backup** under **Pack actions**. The first button adds six
ants at the cleared intersection; the second places another tank and soldier.
Both scripts guard Mission 1 (`M202`). Use Map Lab's **Menu buttons** editor to
change their labels or scripts before rebuilding the pack.
The generated script checks `requiremission M202` before spawning anything.
The generator locates a tree, streetlight, road sign, and bicycle by model and
position near the first wave, then removes those four unlinked props from the
map override. It copies three unlinked car instances into the eastbound street;
their source models have one recognized SSC collision group each. It reports a
clear error if the supplied Map01 has a different layout.
The red-ant trap is a structured Map Lab zone wave with a 35-unit radius. It
arms when Mission 1 starts, while the four timed waves continue normally.
Either live player can spring it in Cooperative Play.
Its trigger is packaged and script-checked; reaching that intersection in a
manual game session still needs a playtest.
The new formation spacing builds and passes the script checker, but still
needs an in-game run; the gameplay log below used the earlier default spacing.

In the game, F1 opens the custom menu. Its **Map Lab** page lists staged packs,
accepts a scenario `.cfg` path, and offers quick ant, spider, and UFO waves.
When launched through the mod loader, the script field starts with the combined
mission script path passed as `edf_exec_mission`. The **Custom wave** controls
let you choose a type, count, and distance around player 1, then spawn it from
the menu.
The script and wave buttons become available after the game boots. A staged
map is chosen before launch; the menu cannot hot-swap an `.xMap` mid-mission.

The original four timed City Ambush waves and earlier map were staged together and run in Mission
1 on 2026-12-27. The exported Map01 decoded with 11,467 instances instead of
11,471. All four waves created 22 enemies with zero spawn failures; the tank
and soldier placements succeeded, and the game reached
`city-ambush-waves-complete` at tick 7029. A gameplay frame was captured in
`out/map-lab-runtime/city-demo-gameplay.png`. The diagnostic log is
`out/native-bridge-run/binding-validation-20261227-074553-b89932c6/game.log`.
The in-game Map Lab page was also opened during Mission 1; choosing **Ant
patrol** resumed gameplay and queued eight ants from `src=map-menu` in
`out/map-lab-runtime/gameplay-menu-run/game.log`.
The city rendered and remained playable in the diagnostic run. The exact
appearance and collision of each removed street prop still need closer visual
review from that corner.
The new car roadblock has passed export and decoded-map checks, but still needs
a live visual and collision playtest before it can be called playable.
The new **Extra ant wave** action script was also executed in Mission 1 through
the mission script entry point: the game created six ants with zero failures
and logged `city-ambush-menu-ants` at tick 5110 in
`out/native-bridge-run/binding-validation-20261227-101549-e0f1a4d9/game.log`.
Its F1 button still needs a visible click test on an unlocked desktop.
The `M202` guard was separately exercised in the rebuilt game: an `M301` script
stopped, while an `M202` script ran in Mission 1
(`out/native-bridge-run/binding-validation-20261227-030330-e9e8d3e2/game.log`).
