CREATE READABLE EXTERNAL TABLE s3poc.read_duckdb_parquet (
    id integer,
    name text
)
LOCATION ('s3://192.168.100.103:18116/rustfs-lakehouse/cloudberry-s3-poc-20261218/duckdb-parquet/ region=us-east-1 config=/home/gpadmin/rustfs-s3-poc.conf')
FORMAT 'PARQUET';
