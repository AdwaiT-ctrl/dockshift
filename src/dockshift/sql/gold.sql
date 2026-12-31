-- Round a five-minute observation UP to a decision boundary. Pick the latest
-- report before filtering, otherwise a closure could reveal an older open row.
CREATE OR REPLACE TABLE panel AS
WITH recent AS (
    SELECT *, time_bucket(INTERVAL '30 minutes',seen+INTERVAL '25 minutes') AS tick
    FROM silver WHERE minute(seen)%30 IN (0,20,25)
), ranked AS (
    SELECT *, row_number() OVER (PARTITION BY tick,id ORDER BY seen DESC) AS priority
    FROM recent
)
SELECT tick,id,name,lat,lon,bikes,docks,capacity,date_diff('second',seen,tick) AS age_s
FROM ranked WHERE priority=1 AND disposition='eligible'
QUALIFY count(*) OVER (PARTITION BY tick) >= 50;

-- No lead() across missing snapshots. Keep unlabeled stations in each decision set.
CREATE OR REPLACE TABLE gold AS
SELECT a.*, b.bikes AS future_bikes,b.docks AS future_docks
FROM panel a LEFT JOIN panel b
ON b.id=a.id AND b.tick=a.tick+INTERVAL '1 hour'
   AND b.capacity=a.capacity AND b.lat=a.lat AND b.lon=a.lon
ORDER BY a.tick,a.id;
