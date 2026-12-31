CREATE OR REPLACE TABLE silver AS
SELECT * EXCLUDE(contract),
    CASE WHEN (contract AND id IS NOT NULL AND seen IS NOT NULL AND minute(seen)%5=0
        AND second(seen)=0 AND length(name) BETWEEN 1 AND 160
        AND lat BETWEEN 53.2 AND 53.5 AND lon BETWEEN -6.5 AND -6.0
        AND capacity BETWEEN 1 AND 150 AND bikes+docks BETWEEN 1 AND capacity)
        IS NOT TRUE THEN 'invalid'
        WHEN NOT service THEN 'closed'
        ELSE 'eligible' END AS disposition
FROM parsed;
