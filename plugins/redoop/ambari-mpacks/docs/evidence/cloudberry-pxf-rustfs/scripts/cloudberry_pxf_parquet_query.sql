SELECT count(*) AS rows, min(id) AS min_id, max(id) AS max_id, count(DISTINCT name) AS distinct_names, sum(id) AS sum_id
FROM s3poc.read_duckdb_parquet_pxf;
SELECT gp_segment_id, count(*) AS rows FROM s3poc.read_duckdb_parquet_pxf GROUP BY 1 ORDER BY 1;
SELECT id, name FROM s3poc.read_duckdb_parquet_pxf ORDER BY id LIMIT 3;
