DROP EXTERNAL TABLE s3poc.read_duckdb_parquet_pxf;
CREATE READABLE EXTERNAL TABLE s3poc.read_duckdb_parquet_pxf (
    id bigint,
    name text
)
LOCATION ('pxf://rustfs-lakehouse/cloudberry-s3-poc-20261218/duckdb-parquet/duckdb_10k.parquet?PROFILE=s3:parquet&SERVER=rustfs')
FORMAT 'CUSTOM' (FORMATTER='pxfwritable_import');
