CREATE READABLE EXTERNAL TABLE s3poc.read_duckdb_csv (
    id integer,
    name text
)
LOCATION ('s3://192.168.100.103:18116/rustfs-lakehouse/cloudberry-s3-poc-20261218/duckdb-csv/ region=us-east-1 config=/home/gpadmin/rustfs-s3-poc.conf')
FORMAT 'CSV' (HEADER);
SELECT count(*) AS rows, min(id) AS min_id, max(id) AS max_id, count(DISTINCT name) AS distinct_names, sum(id) AS sum_id
FROM s3poc.read_duckdb_csv;
SELECT gp_segment_id, count(*) AS rows
FROM s3poc.read_duckdb_csv
GROUP BY 1
ORDER BY 1;
SELECT id, name FROM s3poc.read_duckdb_csv ORDER BY id LIMIT 3;
SELECT id, name FROM s3poc.read_duckdb_csv ORDER BY id DESC LIMIT 3;
