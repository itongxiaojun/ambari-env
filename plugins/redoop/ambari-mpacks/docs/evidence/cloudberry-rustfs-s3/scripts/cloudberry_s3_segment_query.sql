SELECT gp_segment_id, count(*) AS rows
FROM s3poc.read_csv
GROUP BY 1
ORDER BY 1;
