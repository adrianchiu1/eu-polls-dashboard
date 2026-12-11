"""The river of opinion: a weekly left-right centre of gravity per country.

`history` reads past-cycle polls, `fit` estimates each party's weekly support with Stan and `centre`
weights the parties' survey scores by it; `build` merges the per-country results into data/ and fails
closed. Classification tables are in config/river.yaml, thresholds in config/settings.yaml (`river:`).
"""
