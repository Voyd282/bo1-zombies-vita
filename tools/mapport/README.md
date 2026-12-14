# Map port: one area of another game's map as a Black Ops 1 custom map

These tools take a map you export yourself, from your own copy of a game, and turn one area of it into sources for the
**Black Ops 1 Mod Tools**. The Mod Tools compile it into a normal custom map, and the Vita converter
(`BO1 Zombies Converter.bat`) then handles it like any other custom map. The first target is **Town from TranZit**
(Black Ops 2), walkable in the **FREE ROAM** modifier.

There is no game data in this repository and none goes into it. Everything you export and make with these tools comes
from your own copy of the game and stays on your PC: don't share it.

| Script | Step | What it does |
| --- | --- | --- |
| `syntax_test.py` | A | A tiny test map that checks, in a few minutes, the file formats that could not be checked without the Mod Tools |
| `cut_area.py survey` | C | A top-down picture of the whole export with a grid, to find the area |
| `cut_area.py crop` | C | Cuts the area out, lists its textures and props, and estimates its Vita size |
| `to_bo1.py` | D | Writes the Radiant map, the TGA textures, the Asset Manager entries and `mod.arena` |
| `selftest.py` | - | Runs everything on a made-up sample and checks the output (no game data) |

You need Python 3.8 or newer with numpy and Pillow: `py -3 -m pip install numpy pillow`.

## The whole road at a glance

```
Black Ops 2 running TranZit --Husky--> OBJ + MTL + PNG + .map (props)
   --cut_area.py--> Town only (area.obj) + report.txt
   --to_bo1.py--> map_source / texture_assets / source_data / mods folders
   --Asset Manager + Radiant + Launcher--> mods\zm_town_test\zm_town_test.ff
   --BO1 Zombies Converter--> ux0:data/bo1zombies on the Vita, with FREE ROAM
```

## Step 0: get the Black Ops 1 Mod Tools running

1. **Install**: Steam > Library > the drop-down at the top > tick *Tools* > *Call of Duty: Black Ops - Mod Tools* >
   Install. They install into your Black Ops folder (the one with `BlackOps.exe`) and add `bin\`, `map_source\`,
   `raw\`, `source_data\`, `texture_assets\`, `model_export\`, `zone_source\` and more. The game must be installed, in
   English.
2. **Start** `bin\Launcher.exe` from that folder. From the Launcher you open Radiant (the map editor), Asset Manager
   (materials and models), compile maps and build mods.

If they don't run, these are the usual causes, most common first. If none fits, send me the exact error text (or a
screenshot) and which program showed it.

| What happens | Usual fix |
| --- | --- |
| Launcher or Radiant won't start, or a "missing .dll" message (d3dx9_xx.dll, msvcr80.dll, msvcp90.dll ...) | Install the *DirectX End-User Runtime (June 2010)* and the *Visual C++ 2005 and 2008 Redistributables (x86)* from Microsoft. The tools are 32-bit programs from 2011 and need these old libraries, which Windows 10 and 11 don't have by default. |
| Errors writing files, "access denied", the compile stops at once, Asset Manager can't save | The game sits under `C:\Program Files (x86)\`, which Windows protects. Run `Launcher.exe` as administrator (right-click > Properties > Compatibility > *Run this program as an administrator*), or move your Steam library to a folder outside Program Files (Steam > Settings > Storage) and install the tools there. |
| Radiant opens and then crashes, shows a black or broken 3D view, or hangs | Compatibility tab on Radiant's program file in `bin`: tick *Disable fullscreen optimizations* and try *Windows 7* compatibility mode. On a laptop with two graphics chips, make Radiant use the NVIDIA one in the NVIDIA Control Panel. |
| Radiant, Asset Manager or the linker crash on things that should work | The community fix pack **LinkerMod** (github.com/Nukem9/LinkerMod) repairs many bugs in these tools on modern Windows. Use it for the tools only: keep the map plain (no extra features it adds, such as HDR lighting), because the Vita game may not support them. |
| Launcher's compile window shows "leaked" | The map is not sealed. `to_bo1.py` puts a sealed box around the area; if you moved things in Radiant, an entity may now sit outside the box. |
| "Material ... not found" or pink/checker surfaces | The materials were not converted yet: open the `.gdt` in Asset Manager and convert it (step E2). |

## Step A: the syntax test (do this first, about 10 minutes)

Some parts of the map file could not be checked here, because the Mod Tools only run on Windows with the game: the
exact patch syntax Radiant reads, which way a patch faces, the texture scale on patches, and the Asset Manager entries.
`syntax_test.py` writes a tiny map that uses exactly the same writers, so one compile shows whether they're right
before you spend time on Town.

1. `py -3 syntax_test.py C:\port\syntax`
2. Copy the folders inside `C:\port\syntax` (`map_source`, `texture_assets`, `source_data`, `model_export`, `mods`)
   into your Black Ops folder, merging them with what's there.
3. Asset Manager: File > Open `source_data\tz_syntax_test.gdt`, select all its assets, press *Convert*.
4. Radiant: open `map_source\tz_syntax_test.map`. Any error here: send me the message and the line it names.
5. Launcher: pick `tz_syntax_test`, compile BSP (then lights), and run it with `devmap tz_syntax_test`.
6. Tell me:
   - which ramp is coloured from above and walkable: A (red), B (blue), both or neither
   - whether the checkers repeat about every 128 units (a player is about 72 tall)
   - whether the green box is visible and solid
   - whether you can walk past the yellow strip on the floor (you shouldn't: there's an invisible clip wall)

If ramp B is the right one, add `--flip` in step D. If the patches fail completely, use `--world models` in step D
(the area as models plus invisible clip collision) and tell me what Radiant said, so I can fix the patch writer.

## Step B: export TranZit with t6_export.py (in place of Husky)

The 2026 Steam update of Black Ops 2 moved the game's asset tables, so Husky (made for the 2013 game) says "Black Ops
2 is supported, but this EXE is not". `t6_export.py` does the same job and finds the tables itself each time. It only
reads the game's memory. Windows, Python 3.8+, no extra packages.

1. Start Black Ops 2 Zombies from Steam and load TranZit in a **solo** game (never online). Stay in the game.
2. `py -3 t6_export.py check` finds the game and prints a few lines: the table's address, the map's name and counts.
3. `py -3 t6_export.py map C:\port\export` writes `zm_transit.obj` + `.mtl` (game units, z up), `zm_transit.map`
   (the props) and `zm_transit_images.txt` (every texture with its size and where its data is stored).
4. Guns: `py -3 t6_export.py guns C:\port\guns` lists the gun models that are loaded in `guns_list.txt` (pick up or
   buy the guns you want first, so they're loaded). Then `--export <name> ...` or `--all` writes each as OBJ + MTL
   plus `<name>_skin.json` (bones and which bone moves each vertex, for the later step that makes them Vita guns).

Textures are not exported yet: that is the next tool (it reads them from the game's own files, using the list in
`zm_transit_images.txt`). `t6_export_selftest.py` runs it all on a made-up game in memory.

Use `C:\port\export\zm_transit.obj` and `zm_transit.map` in step C wherever it says the Husky files.

## Step B (old): export TranZit with Husky


Husky (by Scobalula, github.com/Scobalula/Husky, Releases page) exports the map that a running Call of Duty game has
loaded: the map's geometry as OBJ with an MTL, its textures as PNG, and a `.map` with the placements of the static
models (props).

1. Start Black Ops 2 Zombies (Steam) and load TranZit, solo. Stay in the game (pause is fine).
2. Start Husky and use its load/export button. Its README has the exact buttons for your version.
3. It writes a folder with the OBJ, MTL, `.map` and the images. Note where, for example `C:\port\husky\zm_transit\`.

I haven't run Husky myself (it needs the running game); the steps above come from its README. If its output looks
different from this (other file types, no images), tell me what's in the folder.

## Step C: find Town and cut it out

1. **Survey**: `py -3 cut_area.py survey C:\port\husky\zm_transit\<name>.obj C:\port\survey`

   Open `C:\port\survey\survey.png`: the whole map from above, coloured by height, with a grid in game units.
   `survey.txt` says how big the export is. If it says the export may be y-up, or the picture looks like a side view,
   run again with `--up y` (and use `--up y` in every command after this).

2. **Find Town** on the picture (the cluster of buildings and streets) and read a box around it off the grid:
   X0 Y0 (bottom left corner) and X1 Y1 (top right corner). Start a little generous.

3. **Crop**:
   `py -3 cut_area.py crop C:\port\husky\zm_transit\<name>.obj C:\port\town --box X0 Y0 X1 Y1 --models C:\port\husky\zm_transit\<name>.map`

   It writes `area.obj` (Town only), `area.png` (to check you got all of Town), `survey_box.png` (your box on the whole
   map), `area_models.txt` (the props in the box) and `report.txt`.

   If `area.png` shows bits of the bus road or the next area, make the box smaller. If the area has a roof, bridge or
   anything high above you don't want, add `--zmax` (and `--zmin` for things far below).

4. **Send me `report.txt`.** It's a small text file with counts and material names, no game data. It tells us whether
   Town fits the Vita, and how much the props add.

## Step D: make the Black Ops 1 sources

`py -3 to_bo1.py C:\port\town\area.obj C:\port\bo1 --name zm_town_test`

Options you may need:
- `--flip` if the syntax test showed ramp B is right
- `--world models` if patches didn't work in the syntax test (or Radiant is too slow with Town's patch count)
- `--clip` adds simplified invisible collision (on by itself with `--world models`); use it if you fall through
  patches
- `--spawn X Y Z` a player start of your choice, in the export's coordinates (read them off `area.png`); otherwise the
  script picks a big, low piece of floor near the middle
- `--sky <material>` a sky material for the inside of the box around the map (otherwise the sky is black)
- `--props C:\port\town\area_models.txt --prop-dir <folder>` places the props whose `.xmodel_export` files are in that
  folder (props are a later step, see below)

It writes `C:\port\bo1\` with the Mod Tools' own folders, plus `zm_town_test_notes.txt` (how far the area was moved,
the material table, missing textures). The area is moved so its middle is at 0 0 and its lowest point at height 0.

## Step E: compile it

1. Copy the folders inside `C:\port\bo1` into your Black Ops folder (merge).
2. Asset Manager: File > Open `source_data\zm_town_test.gdt`, select all its assets, *Convert*. This makes the
   materials (and the models, with `--world models`).
3. Radiant: open `map_source\zm_town_test.map`. It's a big file: the first load can take a while. Look around once.
4. Launcher: compile `zm_town_test` with **BSP only** first (quick: it shows whether the geometry is accepted), then
   again with lights.
5. Walk it on the PC: `devmap zm_town_test` from the game's console. Check floors, walls,
   stairs and that you can't fall out.

## Step F: make it a zombies map, then the Vita

The Vita game starts maps as zombies maps (`gametype "zom"` in `mod.arena`), and FREE ROAM hooks into the zombies
scripts. So the map needs the usual zombies pieces: the level script that starts the zombies mode, its zone source file
and a zone volume. `to_bo1.py` already places the player start and four `initial_spawn_points` structs, which the
zombies scripts look for.

1. Take the zombies pieces from the zombies map template you use (the Mod Tools' own, or the community template most
   Black Ops 1 custom maps start from): the level script, the client script, the zone source file, and one zone
   volume brush covering the playable part of Town (named as the template names its start zone).
2. Launcher: build the mod `zm_town_test`. You should get `mods\zm_town_test\zm_town_test.ff`; `mod.arena` is already
   there.
3. Run `BO1 Zombies Converter.bat`, tick *Town (TranZit test)* under the custom maps, convert, and copy
   `converter\output\bo1zombies` to `ux0:data/` as usual. `report.txt` says how much memory it took and what it made
   smaller.
4. On the Vita (or in Vita3K): Play > the map > tick FREE ROAM.

## What to send me

| After | Send |
| --- | --- |
| Step 0 if the tools don't run | the exact error and which program showed it |
| Step A | the four answers, and any Radiant or compile error with its line |
| Step C | `report.txt` from the crop |
| Step E | the compile errors (the Launcher's console window), or what's wrong when walking |
| Step F | the converter's `report.txt` |

None of these hold game data. Don't send the exported files, textures or compiled map.

## Later steps (not in this milestone)

- **Props**: Husky's `.map` places TranZit's static models (cars, poles, fences, furniture). Their models can be
  exported with Greyhound (by the same author) as `.xmodel_export`; then `--props` and `--prop-dir` place them, and
  their materials need entries too.
- **Lighting**: the compiler's lights replace TranZit's own; your path tracer (`perf/tools/vct`) works on the compiled
  map's lightmaps as for any map.
- **Playable Town**: perk machines, the box, wall buys and doors from Black Ops 1's own zombies prefabs; pathnodes for
  the zombies.
- **TranZit's own features** (the bus, the fog, buildables) would be new scripting. The whole map in one load is
  unlikely to fit the Vita.

## What was checked and what was not

- Checked here, on made-up sample maps (`selftest.py`): survey and crop keep exactly the triangles in the box and find
  the textures; every brush face points out of its brush; patches have 2 rows of 2 vertices; textures come out at
  power-of-two sizes with cut-outs (fences) marked for alpha test; props move with the area; a 320,000-triangle area
  goes through all steps in about 25 seconds.
- Not checked (no Mod Tools, Husky or game here): Radiant's exact patch syntax and facing, the patch texture scale,
  the Asset Manager keys in the `.gdt` (`materialType`, `colorMap`, `surfaceType`, `alphaTest`), the worldspawn sun
  keys, Husky's real output layout. Step A finds out most of this in one compile.
