# Data notice (draft)

> Phase 2 status: `data/` holds DAWUM-derived rows (`polls_DE.csv`), SwedishPolls-derived rows
> (`polls_SE.csv`) and Wikipedia-derived rows (the other 16 `polls_<CC>.csv` files). No poll file
> mixes sources. Party
> files under `config/parties/` reuse Europolls' Party Facts ids and take names and colours from
> Wikipedia table headers; `tests/fixtures/wikipedia/` holds reduced copies of five article
> revisions and `tests/fixtures/dawum/` a cut of the DAWUM database, each under its source's licence.

Draft for the owner to confirm before the repository is published. It records what each source's
licence asks for as read on 23 Nov 2026. It is not legal advice.

## Sources and their terms

| Source | Used for | Licence | What it asks |
| --- | --- | --- | --- |
| English Wikipedia, opinion-polling articles | Polls for most contests | CC BY-SA 4.0 | Credit Wikipedia contributors, link the article revision, state changes, release derived data under the same licence |
| Europolls (Giuseppe Forte), github.com/gfrt0/europolls | Parser approach and party mappings | Code MIT; data CC BY-SA 4.0 | Keep the MIT notice with reused code; credit and share-alike for reused data |
| DAWUM, dawum.de | German federal and state polls | ODC Open Database License (ODbL) 1.0 | Name and link dawum.de and the licence; a published derived database is itself under ODbL |
| SwedishPolls, github.com/MansMeg/SwedishPolls | Swedish polls | MIT and CC0 badges in its README | Credit as good practice |
| Chapel Hill Expert Survey 2024, chesdata.eu | Left-right scores (`lr_score` in `config/parties/`) | None stated on its page (read 23 Nov 2026); it asks for a citation | Owner's decision, 23 Nov 2026: republish the general left-right score per party with the citation. Cite Rovny et al. (2025), Electoral Studies 97, doi:10.1016/j.electstud.2025.102981, wherever scores are shown. The survey's file is not stored here |

## What this repository does about it

- Every poll row carries its `source_url` and pinned `source_rev`.
- The dashboard shows an attribution line per source on every tab that uses it. For DAWUM the wording
  is "Daten von dawum.de (Open Database License (ODbL))", with both links.
- The normalised files under `data/` are released under the licence of the source they derive from:
  CC BY-SA 4.0 for Wikipedia-derived rows, ODbL 1.0 for DAWUM-derived rows. The `adapter` column says
  which is which.
- The individual poll figures were produced by the polling organisations named in each row.

## Still to decide

- Decided: the code is MIT-licensed (`LICENSE`), chosen by the owner on 10 Dec 2026. The data files keep
  their sources' licences, as set out above.
- Whether mixing CC BY-SA and ODbL rows in one file is acceptable, or whether DAWUM-derived data should
  sit in files of its own. The safe default is separate files per adapter. So far no file mixes them:
  each country file comes from one adapter. `averages_<CC>.csv` and `pollster_weights.csv` are computed
  from those rows and carry the same terms; `pollster_weights.csv` and `results.csv` hold rows from
  both sources, keyed by contest, and need this decision before Phase 5.
