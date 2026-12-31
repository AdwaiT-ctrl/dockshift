-- Parse as text first. DuckDB integer casts alone would round fractional counts.
CREATE OR REPLACE TEMP TABLE parsed AS
SELECT
    strptime(last_reported,'%Y-%m-%d %H:%M:%S') AS seen,
    CASE WHEN regexp_full_match(station_id,'[1-9][0-9]{0,5}') THEN station_id::INTEGER END AS id,
    trim(name) AS name, lat::DOUBLE AS lat, lon::DOUBLE AS lon,
    CASE WHEN regexp_full_match(num_bikes_available,'[0-9]{1,3}') THEN num_bikes_available::SMALLINT END AS bikes,
    CASE WHEN regexp_full_match(num_docks_available,'[0-9]{1,3}') THEN num_docks_available::SMALLINT END AS docks,
    CASE WHEN regexp_full_match(capacity,'[0-9]{1,3}') THEN capacity::SMALLINT END AS capacity,
    is_installed::BOOLEAN AND is_renting::BOOLEAN AND is_returning::BOOLEAN AS service,
    system_id='dublin_bikes' AND is_installed IN ('true','false') AND
        is_renting IN ('true','false') AND is_returning IN ('true','false') AS contract
FROM read_csv($files,header=true,all_varchar=true,auto_detect=false,delim=',',
    quote='"',escape='"',strict_mode=true,
    columns={'system_id':'VARCHAR','last_reported':'VARCHAR','station_id':'VARCHAR',
      'num_bikes_available':'VARCHAR','num_docks_available':'VARCHAR','is_installed':'VARCHAR',
      'is_renting':'VARCHAR','is_returning':'VARCHAR','name':'VARCHAR','short_name':'VARCHAR',
      'address':'VARCHAR','lat':'VARCHAR','lon':'VARCHAR','region_id':'VARCHAR','capacity':'VARCHAR'});
