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
| 2 | Test room: an original room (floor, walls, collision, light) written into a map zone, walkable with FREE ROAM | next, planned from your step 1 report |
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

## Checking the tools here

```
python3 -I tools/builder/selftest.py
```

Builds two small models that share a material and a bone list, plus a map entity string, writes them into a zone,
reads it back with the zone reader, and rewrites it: the stream must come out byte for byte the same.

## Limits

- Structures built from scratch (not copied from your zones) go out inline unless the builder marks them shared, so a
  structure two assets use is written twice. Fine for a test room.
- Tested on made-up structures only. Your step 1 report is the first test on real map data.
