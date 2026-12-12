# GUN POOL tools

Builds the GUN POOL packs (extra mystery box guns on every original map) from Vita-converted custom map zones.
The weapon models are ripped: the packs and their inputs stay private (project files), only these tools are in git.

- `list_zone.py` weapon/asset lister, `make_zmap.py` zone map (.zmap) of any zone without a PC run, `make_stock_lists.py` the game
  zones' asset lists (`stock/*.tsv`, used to rename kept assets that clash with the game's own).
- `slim_guns.py` cuts a custom map's mod.ff down to chosen guns (generalised from the NUKETOWN GUNS slim.py): args
  `<mod.ff> <zmap> <stock tsv dir> <out.ff> <report> <guns,comma> <alias regex> <extra weapons> <empty-model regex>`.
  The empty-model regex matters: the default would empty `bo3_*` models, which are the PORT guns. Env `WSCALE`, `LPS`, `WMODE` try
  the low-poly step (made PORT bigger, not used).
- `select_images.py` keeps the images a slimmed zone names (the old 1075 -> 227 step).
- `build_pack.py <pack.json> <out>` builds one pack: slim zone, images, box script (`add_gun`, stock guns added, swapped-out guns
  taken out with `level.zombie_include_weapons[name] = false`), `_hooks.gsc`, `vita_mod.txt` (`maps original`).
- Linux meshoptimizer for `converter/tools/model_lowpoly.py`: `g++ -O2 -shared -fPIC -o libmeshopt.so src/*.cpp` (all but
  module.cpp from the pip sdist), then `MESHOPT_LIB=...`.
