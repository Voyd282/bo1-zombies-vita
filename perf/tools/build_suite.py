#!/usr/bin/env python3
"""Build the methodology test suite: one BENCH app per preset, each with its own title ID, LiveArea bubble and log.

Usage: python3 build_suite.py <sprint-circle base.vpk> <out dir> [v1|v2|zl|c3]
v1 (default): the 8-app methodology suite of 2026-12-08 (on hold, superseded by v2).
zl: the zombie LOD app (BOZB00022, bench_plan zlod).
v2: the consolidated hardware package (EXPERIMENT_CATALOG.md): LV and LX run the lever schedule (bench_plan levers),
LX with the exact server paths and scriptperf on for the whole run; GX is the optional GPU probe.
Writes <out dir>/bo1zombies-SUITE-<id>.vpk for every entry of SUITE and <out dir>/SUITE_MANIFEST.txt (title IDs, logs,
presets, MD5s). The base VPK is only read. All apps run the BENCHMARK modifier for 1 cycle (about 5 minutes).
"""
import hashlib, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
# id, title ID, preset, what it measures
SUITE = [
    ('P1', 'BOZB00011', 's1_p1', 'reference: release settings + standard profiler (p1). Run first and last'),
    ('SF', 'BOZB00013', 's3_sf', 'bo1_mod_svfast 1, everything else as P1 (compare with P1, between runs)'),
    ('SP', 'BOZB00014', 's4_sp', 'bo1_mod_scriptperf 1, everything else as P1 (compare with P1, between runs)'),
    ('P0', 'BOZB00010', 's0_p0', 'profiler overhead: frame timing only (compare with P1)'),
    ('P2', 'BOZB00012', 's2_p2', 'profiler overhead: detailed profilers (compare with P1)'),
    ('MF', 'BOZB00015', 's5_mf', 'r_vita_midflush 128 / 0 switched every 5 s (in-run A/B), else as P1'),
    ('GX', 'BOZB00016', 's6_gx', 'GPU probe: bo1_vita_gpuexp modes 0 / 2 (normal / 32x32 picture) every ~6 s'),
    ('MO', 'BOZB00017', 's7_mo', 'benchmark-mod overhead: bench_noop 0 / 1 every 5 s (read idle and horde only)'),
]

SUITE_V2 = [
    ('LV', 'BOZB00020', 's8_lv', 'release settings + profiler; lever schedule: idle midflush 128/0, film <yours>/1; '
                                 'full horde ailod 0/1, midflush 128/0 (in-run A/B per lever). Reference for LX'),
    ('LX', 'BOZB00021', 's9_lx', 'as LV + exact server paths (sectorlist, moveaway, teammove, sentientcopy, entcontents, '
                                 'sentientscan, entboxcache = 1) + scriptperf 1 for the whole run (compare with LV)'),
    ('GX', 'BOZB00016', 's6_gx', 'optional GPU probe: bo1_vita_gpuexp modes 0 / 2 (normal / 32x32 picture) every ~6 s'),
]

# zombie LOD test (2026-12-08): one app, the release settings + profiler, the zlod plan (r_lodScaleSkinned A/B in the
# full horde)
SUITE_ZL = [
    ('ZL', 'BOZB00022', 's10_zl', 'release settings + profiler; full horde: r_lodScaleSkinned <yours>/8 for 120 s, then '
                                  '<yours>/16 for 60 s (in-run A/B every 5 s): fewer zombie triangles'),
]


# 4th CPU core test (2026-12-08): release settings + profiler, no levers, eboot with the core3 affinity patch
# (make_bench_vpk.py --core3). Needs the CapUnlocker kernel plugin on the Vita; compare its horde with LV / run 1.
SUITE_C3 = [
    ('C3', 'BOZB00023', 's1_p1', 'release settings + profiler, threads allowed on CPU core 3 (eboot patch; needs '
                                 'CapUnlocker). Compare the horde with LV / run 1 (between runs)'),
]


def main():
    base, out = sys.argv[1], sys.argv[2]
    which = sys.argv[3] if len(sys.argv) > 3 else 'v1'
    suites = {'v1': SUITE, 'v2': SUITE_V2, 'zl': SUITE_ZL, 'c3': SUITE_C3}\n    if which not in suites:\n        raise SystemExit('unknown suite %r; choose one of: %s' % (which, ', '.join(suites)))\n    suite = suites[which]
    os.makedirs(out, exist_ok=True)
    lines = ['BO1 Zombies BENCH test suite (built from %s, MD5 %s)' % (
        os.path.basename(base), hashlib.md5(open(base, 'rb').read()).hexdigest()), '',
        'id  title ID   bubble name          log (ux0:data/bo1zombies/)   preset   VPK MD5', '']
    for i, tid, preset, what in suite:
        vpk = os.path.join(out, 'bo1zombies-SUITE-%s.vpk' % i)
        log = 'perf_' + i.lower()
        subprocess.run([sys.executable, os.path.join(HERE, 'make_bench_vpk.py'), base, vpk, '--preset', preset,
                        '--title-id', tid, '--title', 'BO1Z BENCH ' + i, '--log', log, '--banner', 'BENCH ' + i] + (['--core3'] if i == 'C3' else []),
                       check=True, stdout=subprocess.DEVNULL)
        md5 = hashlib.md5(open(vpk, 'rb').read()).hexdigest()
        lines.append('%-3s %s  %-20s %-28s %-8s %s' % (i, tid, 'BO1Z BENCH ' + i, log + '.log', preset, md5))
        lines.append('    ' + what)
    open(os.path.join(out, 'SUITE_MANIFEST.txt'), 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
