# Captures

One folder per physical-hardware capture: `YYYY-MM-DD_HHMMSS[_label]/`.

For the consolidated v2 suite, select the matching app ID and log:

```sh
python3 perf/tools/fetch_capture.py <vita-ip> --title-id BOZB00020 --log perf_lv.log --label LV
python3 perf/tools/fetch_capture.py <vita-ip> --title-id BOZB00021 --log perf_lx.log --label LX
python3 perf/tools/fetch_capture.py <vita-ip> --title-id BOZB00016 --log perf_gx.log --label GX
```

Each capture contains `raw/` (selected log, settings and matching cmdline),
`workload.json`, and `analysis/`. Raw data is preserved if analysis fails.
Emulator runs and cloud self-tests do not belong here. No proprietary game data
is fetched or stored.
