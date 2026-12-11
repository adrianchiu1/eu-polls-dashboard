# data/

Written by `python -m pipeline.run` (the daily fetch workflow), never by hand.

Files and columns are listed in `schemas/data_columns.yaml` and `SPEC.md` section 6. Rows derived from
Wikipedia are CC BY-SA 4.0 and rows derived from DAWUM are ODbL 1.0; see `NOTICE-DATA.md`.

The river of opinion has its own files, written by `.github/workflows/river.yml` once a week
(`python -m pipeline.river.fit` per country, then `python -m pipeline.river.build`):

- `river_weekly.csv`: one row per country and week; for each of overall, economy, social, immigration
  and eu, the median position and its 10th and 90th percentiles, on a scale of -5 to +5.
- `river_waves.csv`: each country's position at each Chapel Hill survey wave.
- `river_meta.json`: when each country was last fitted, and which countries were kept back as stale.
- `history/polls_<CC>.csv.gz`: poll readings from past election cycles, each with its pinned Wikipedia
  revision (CC BY-SA 4.0). Rebuilt only by `python -m pipeline.river.history`.
