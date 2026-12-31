# Recorded station snapshots

Source: [Dublinbikes API DCC](https://data.smartdublin.ie/en/dataset/dublinbikes-api), Smart Dublin, Dublin City Council and JCDecaux, [Creative Commons Attribution](https://opendefinition.org/licenses/cc-by/).

These are filtered, gzip-compressed samples of the April, May and June 2026 station status downloads. They contain the original header and original record text. For station IDs up to 64, retain the latest report at the hour or up to ten minutes earlier for each hour from 06 through 20. Each partition keeps its original timestamps. No data is generated or interpolated.

Only offline tests use this subset. The worker discovers full monthly files via the catalog and retrieves current station status independently.
