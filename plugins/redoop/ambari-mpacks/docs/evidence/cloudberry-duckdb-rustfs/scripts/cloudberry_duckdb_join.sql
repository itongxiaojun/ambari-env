SELECT count(*) AS joined_rows
FROM s3poc.read_duckdb_csv d
JOIN s3poc.read_csv c USING (id)
WHERE d.name = c.name;
