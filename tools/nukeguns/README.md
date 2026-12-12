# NUKETOWN GUNS slimmer (tools/nukeguns)

`slim.py` cuts the converted Nuketown Zombies `mod.ff` down to the guns (see the header of the script);
`stock_names.py` lists the game's own assets (the `.tsv` folder `slim.py` takes as its third argument; use only
the zones a map loads, e.g. Kino: code_*, common_zombie(+patch), patch, zombie_theater(+patch), English ones).
The Nuketown assets themselves are the user's own data and are not in git.

    python -I tools/nukeguns/stock_names.py <zone dir> <tsv dir>
    NUKEGUNS_MOD_DIR=<mod folder with maps/*.gsc and animtrees> python -I tools/nukeguns/slim.py <mod.ff> <mod.zmap> <tsv dir> <out.ff> <report>

(`mod.zmap`: `zr_runtime.Zone(...).load_zone()` then `zone.write_zmap(path)`.)

## 2026-12-10 fix: guns in bind pose (F2000, Desert Eagle, P90, others)
A weapon file names its animations (`viewmodel_p90_ADS_up`, `_ADS_down`, `_ADS_fire`, reflex ADS ...) by text, not by
a link, so the slimmer's "keep what kept assets point at" left them out; the game then logged
`waits for xanim 'viewmodel_p90_ADS_up' (entry missing)` and the viewmodel stood in its rest pose, huge or floating.
Now every anim that starts with the gun prefix of a kept `viewmodel_<gun>_idle` is kept (+17 anims, +0.1 MB).
Vita3K: F2000, Desert Eagle, P90, MG4, Glock + upgraded versions correct; all 28 guns (56 weapons) given with no
missing xanim/xmodel lines.
