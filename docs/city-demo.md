# City Ambush demo

This demo remixes a small Map01 street corner, adds four timed enemy waves,
and places a tank and allied soldier after the waves
for Mission 1 (`M202`). It uses the extracted game's own map assets and writes all
outputs to new folders. The original extraction is left intact.

```powershell
python tools/make_city_demo.py "E:/path/to/extracted/Map01/Map01.xMap" out/city-demo-001
python tools/mods.py stage "E:/path/to/extracted" out/city-demo-001 E:/edf2027-city-stage city-ambush
```

Open `out/city-demo-001/city-ambush.json` in Map Lab to adjust the object moves
or waves. Rebuild into a **new** mod folder after editing. The generated mod is
`out/city-demo-001/city-ambush`, with a patched `assets/Map01/Map01.xMap`, a
`scripts/mission.cfg`, and `mod.json`. The mod loader can stage and launch it.
The generated script checks `requiremission M202` before spawning anything.

In the game, F1 opens the custom menu. Its **Map Lab** page lists staged packs,
accepts a scenario `.cfg` path, and offers quick ant, spider, and UFO waves.
When launched through the mod loader, the script field starts with the combined
mission script path passed as `edf_exec_mission`. The **Custom wave** controls
let you choose a type, count, and distance around player 1, then spawn it from
the menu.
The script and wave buttons become available after the game boots. A staged
map is chosen before launch; the menu cannot hot-swap an `.xMap` mid-mission.

The updated City Ambush asset override, all four waves, and the tank and
soldier placements were tested together with Mission 1 on 2026-12-27. All
objects were created, the game reached `city-ambush-waves-complete`, and it
quit normally. The diagnostic log is
`out/native-bridge-run/binding-validation-20261227-015709-3c58fdcc/game.log`.
The in-game Map Lab page was also opened during Mission 1; choosing **Ant
patrol** resumed gameplay and queued eight ants from `src=map-menu` in
`out/map-lab-runtime/gameplay-menu-run/game.log`.
Visual placement and collision of the moved objects still need an in-game review.
The `M202` guard was separately exercised in the rebuilt game: an `M301` script
stopped, while an `M202` script ran in Mission 1
(`out/native-bridge-run/binding-validation-20261227-030330-e9e8d3e2/game.log`).
