# Retail debug material found on the extracted disc

The extracted EDF 2017 game files on this PC contain 56 scripts in `Bat/`.
They appear to be inputs for the developers' console retained in the retail
executable. The recompiled function `sub_820C02B0` registers its command
handlers, and [console.md](console.md#how-it-works-the-game-side) documents the
engine calls behind them. The original console's input route has not been
shown to work in normal play, so Map Lab displays these scripts as read-only
references. EDF2027's own backtick console uses a different command set.

`Bat/Test.bat` names `map map01`, positions a camera, creates ants, a carrier,
a helicopter, allied soldiers, and a player. Other files include ant, spider,
UFO, robot, and vehicle AI tests. Their common commands are `camerapos`,
`object`, `objectteam`, `map`, `player`, `objectai`, and `objectgenerate`.
Less common commands include `freecam`, `difficulty`, `armor`, `mission`,
`unlockweapon`, and `safearea`. Names such as `Object/IKTest.Sgo` and
`Object/SampleObject.Sgo` are also present; their contents and runtime behavior
have not been validated.

In Map Lab, choose **Game files** and the extracted folder, then **Browse retail
debug scripts** to inspect the original text. Do not feed those `.bat` files to
the EDF2027 console without translating and validating their commands.
