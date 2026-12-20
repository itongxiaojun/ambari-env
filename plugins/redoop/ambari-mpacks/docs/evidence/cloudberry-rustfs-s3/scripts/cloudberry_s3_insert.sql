INSERT INTO s3poc.write_csv
SELECT i, 'name_' || i::text
FROM generate_series(1, 10000) AS t(i);
