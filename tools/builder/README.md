# Map builder: zones written without the Mod Tools

The goal: turn a map you make or export (a test room first, later an area like Town from TranZit) straight into a
zone the Vita game loads, with no Black Ops 1 Mod Tools.

There is no game data in this folder and none goes into it. The tools read your own converted game on your PC and
write their output on your PC.

## How it works

The converter's zone reader (`converter/zonereader`) is generated from the engine's own loading code, so it knows the
layout of every structure a zone holds and the order the engine reads them in. `zw.py` runs that same reader
backwards: each time the reader would take bytes from a zone, the writer takes them from a structure it was given and
writes them out. A zone written this way is read by the game with the code that reads the converter's own zones.

Pointers go out the way the engine expects them: inline (the structure follows), inserted (the engine keeps a slot
for later references to an asset), by offset (a structure written earlier) or by alias (an asset written earlier).

## The steps

| Step | What | State |
| --- | --- | --- |
| 1 | `rewrite_zone.py`: rewrite your converted zones with the writer and check they come out byte for byte the same; survey what each map's world holds | done: 28 of 28 of your converted zones rewrite byte for byte (2026-12-13) |
| 2 | `build_testroom.py`: an original room (floor, walls, ceiling, a crate, a pillar, collision, the map's light) written into Nacht's zone, walkable with FREE ROAM | built and tested on a made-up zone; waiting on your test in Vita3K |
| 3 | Bigger areas: collision and visibility for many rooms, then AI paths, zones and spawners so zombies can walk | later |
| 4 | Town: the area `cut_area.py` cuts from your TranZit export, through this builder | later |

## Step 1: run the rewrite test on your converted game

You need Python 3 (no extra packages) and the copy of your converted game on your PC (the folder you copy to
`ux0:data/bo1zombies`).

```
py -3 -I tools\builder\rewrite_zone.py C:\path\to\bo1zombies\zone --report rewrite_report.txt
```

It goes through every `.ff` in that folder (a big map takes a few minutes) and writes `rewrite_report.txt`: for each
zone, whether it came out the same, and for each map, how many bytes each part of its world takes (graphics, collision,
AI paths, entities). The report holds names and sizes only. Send it back: it decides how the test room is built.

Nothing is written next to your zones. `--out <folder>` saves the rewritten zones too; when the check says "same"
they hold exactly the same data, so there is nothing to test in Vita3K yet.


## Step 2 prep: a closer look at a map's world

`world_dump.py` writes one map's world structures word by word (which words are pointers, which are counts), the first
records of each array, and the start of its entity string. It changes nothing.

```
py -3 -I tools\builder\world_dump.py C:\path\to\bo1zombies\zone\zombie_cod5_prototype.ff --out world_dump.txt
```

## Step 2: build the test room into Nacht

```
py -3 -I tools\builder\build_testroom.py C:\path\to\bo1zombies\zone\zombie_cod5_prototype.ff --out zombie_cod5_prototype.ff.testroom --report testroom_report.txt
```

It reads Nacht's zone (it changes nothing there) and writes a new zone with the room in place of Nacht's world, around
the players' start point:

- **Drawing:** Nacht's surfaces and props go; the room's 15 faces come in, with 4 original textures made by the script
  (concrete floor, brick walls and pillar, plaster ceiling, wooden crate), on copies of the material of the nearest opaque floor (never a decal or blend layer) under
  the start point. Nacht's lighting (lightmap, light grid, sun) stays, so the room is lit like that spot of Nacht.
- **Collision:** 8 solid boxes (floor, ceiling, 4 walls, crate, pillar). Nothing else in the map collides.
- **Kept:** entities, scripts, AI paths, spawners: the game still loads Nacht's scripts. Play it with FREE ROAM so no
  zombies come (they would walk through the room's walls).

To try it: back up `zombie_cod5_prototype.ff`, copy the new file in its place under that name, and load Nacht in
Vita3K with the FREE ROAM modifier. Copy the backup back to undo.

Options: `--map-textures` keeps the floor's own material on every face (no new images); `--keep-props` keeps Nacht's
static models and props (they float around the room, as a test of drawing only); `--origin x y z` builds the room
around another point.

## Checking the tools here

```
python3 -I tools/builder/selftest.py
```

Builds two small models that share a material and a bone list, plus a map entity string, writes them into a zone,
reads it back with the zone reader, and rewrites it: the stream must come out byte for byte the same.

```
python3 -I tools/builder/testroom_selftest.py
```

Builds a small made-up map (world, collision, lightmaps, a material, entities), builds the room into it with both
vertex layouts and each option, reads the result back and checks the room's surfaces, materials, images, cells,
brushes and leafs.

## Limits

- Structures built from scratch (not copied from your zones) go out inline unless the builder marks them shared, so a
  structure two assets use is written twice. Fine for a test room.
- `build_testroom.py` is tested on a made-up map only. Its first run on Nacht is yours, and Vita3K is the first place
  the room is seen.
- The room keeps Nacht's visibility cells and lighting. Where the room's walls stand inside what were Nacht's walls,
  the light can be dark or odd; that is expected for this test.

## Step 3 helper: path_dump.py (read only)

```
py -3 -I tools\builder\path_dump.py C:\path\to\bo1zombies\zone\zombie_cod5_prototype.ff --out path_dump.txt
```

Writes how the map stores its zombie paths (the path nodes, their links, the node-to-node visibility and the lookup
tree in gameworld_sp) next to the node entities of the entity string, plus every entity that is not a path node or a
light (spawners, spawn points, zone volumes, doors). Nothing is changed. Its output decides the path data that the
step 3 builder writes for built rooms.

## Step 3, part 1: a grid of rooms (--rooms)

```
py -3 -I tools\builder\build_testroom.py C:\path\to\zombie_cod5_prototype.ff --out zombie_cod5_prototype.ff.rooms --report rooms_report.txt --rooms 2x2
```

Builds COLS x ROWS rooms of 512 units, each joined to its neighbours by a 96 x 160 doorway (two wall pieces and a
lintel, all solid), the start room around the start points, a crate in the farthest room and a pillar in the next.
Only faces that can be seen are drawn. The self-test walks a player-sized box from the start and checks that every
room can be reached through the doorways and nothing lets it out. Still to come in step 3: visibility cells per room
and spawn points in the rooms.

## Step 3, part 2: zombie paths (paths.py)

Every build now writes its own zombie path nodes in place of the map's (the single room and --rooms alike): a node
every 128 units over the floor, kept 16 units clear of anything solid, one in each doorway, links between near nodes a
zombie can walk between in a straight line, node-to-node visibility at eye height, and the lookup tree. The map's
path node entities in the entity string are swapped for the new nodes, in the same order. The layout (node, link,
visibility bits, tree) comes from Nacht's path dump; paths.py's docstring has it. The self-test checks that every
node is reachable from node 0, every link is a clear straight walk, visibility goes both ways, the tree finds every
node, and the zone rewrites byte for byte. path_dump.py now also checks the visibility layout and finds the entity
string inside the clip map.

The map's own script models and script brush models that stay in the zone (Nacht's mobile generator, its window
boards) are kept 48 units clear of, by their origin, since the game reported a node under the generator as "in
solid". path_dump.py now scores a dozen ways of reading the visibility bits (linked and close nodes should see each
other) and writes the bits whole to a second file, `<out>_vis.bin`, because the first guess did not fit Nacht's
data.

## Step 3, part 3: zombies in the rooms (--zombies)

Nacht's own bits turned out to be a full square, row by row (bit i * count + j, every node seeing itself), so the
builder now writes that, with the whole last row kept.

`--zombies` moves the map's zombie spawners and entrances (the exterior_goal structs at its windows) onto path nodes
outside the start room, and takes the windows' pieces (boards, clip, attack spots) out. Each entrance becomes open
(no target, script_noteworthy no_blocker), so a zombie that reaches it goes straight on to the players. The zone
volumes move too: the start zone's to the start points, the other zones' to the other rooms, so the start zone's
spawners are live while you stand in the start room. To watch it, run FREE ROAM with `+set froam_zombies 1` (god
mode stays on; the log gets "freeroam: zombies alive N, nearest D units").

Unverified on the game: that the retail entrance code takes an open entrance this way, and that a moved zone volume
still covers the start points (the builder moves each volume by its origin; its size stays the map's).
