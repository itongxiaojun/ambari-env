# JIRA Draft: BIGTOP stack heap properties are persisted without JVM units and break NameNode/DataNode startup

| Field | Value |
| --- | --- |
| **Project** | Ambari |
| **Type** | Bug |
| **Priority** | Critical |
| **Affects Version/s** | 3.1.0, trunk |
| **Components** | stacks/BIGTOP, ambari-web |
| **Labels** | bigtop, hdfs, hbase, heap, startup, configuration |
| **Environment** | Ambari 3.1.0.0-SNAPSHOT; BIGTOP 3.2.0 / 3.6.0 stack resources; Rocky Linux 8.10; HDFS HA |

## Summary

BIGTOP `hadoop-env.xml` and `hbase-env.xml` insert heap properties into JVM options without a unit suffix. When Ambari UI, REST, or a Blueprint writes a plain integer MB value such as `6144`, the generated `hadoop-env.sh` contains `-Xms6144 -Xmx6144`; the JVM interprets this as 6144 bytes and refuses to start:

```text
Error occurred during initialization of VM
Too small maximum heap
```

This breaks NameNode and DataNode startup. The same pattern exists for HBase Master and RegionServer heap properties.

This is a concrete recurrence of AMBARI-4933 and is closely related to AMBARI-15068.

## Description

The BIGTOP HDFS stack template contains:

```text
export HADOOP_NAMENODE_INIT_HEAPSIZE="-Xms{{namenode_heapsize}}"

-Xms{{namenode_heapsize}} -Xmx{{namenode_heapsize}}

${HADOOP_NAMENODE_INIT_HEAPSIZE} -Xmx{{namenode_heapsize}}

HADOOP_DATANODE_OPTS="... -Xmx{{dtnode_heapsize}} ..."
```

The properties are defined as integer MB values (for example `namenode_heapsize = 6144`), but the template does not append `m`. The resulting JVM option is therefore interpreted as bytes.

The HBase template has the same issue:

```text
-Xmx{{master_heapsize}}
-Xms{{regionserver_heapsize}} -Xmx{{regionserver_heapsize}}
```

### Observed failure

On a 3-node BIGTOP 3.3.0 cluster using the BIGTOP 3.2.0 stack resources:

1. NameNode heap was changed in the new Ambari Web UI to 6 GB.
2. Ambari persisted `hadoop-env/namenode_heapsize = 6144` (MB, no unit).
3. The generated `/etc/hadoop/conf/hadoop-env.sh` contained:

```bash
HADOOP_NAMENODE_INIT_HEAPSIZE="-Xms6144"
HADOOP_NAMENODE_OPTS="... -Xms6144 -Xmx6144 ..."
```

4. Both NameNode processes failed during JVM initialization:

```text
Error occurred during initialization of VM
Too small maximum heap
```

5. Setting the property to `6144m` and restarting HDFS succeeds; the resulting JVM options are:

```bash
-Xms6144m -Xmx6144m
```

### Why this happens in the new UI

The new Ambari UI contains the following logic in `ambari-web/latest/src/hooks/useConfigSaver.tsx`:

```ts
const addM = (name: string, value: string) => {
  return (
    typeof value === "string" &&
    heapsizeRegExp.test(name) &&
    !heapsizeException.includes(name) &&
    !value.endsWith("m")
  );
};
```

`namenode_heapsize` and `dtnode_heapsize` are not in `heapsizeException`, so the intention is to append `m`. However, the `typeof value === "string"` guard means a numeric value produced by the slider/configuration state is not normalized. The persisted value is `6144`, not `6144m`.

The classic UI (`configs_saver.js`) does not have this string-type guard and appends `m` for `_heapsize` properties. HDP historically depends on that classic UI behavior; HDP stack templates also contain the same missing unit (see AMBARI-4933 and AMBARI-15068).

The result is a three-way contract mismatch:

| Layer | Expectation |
| --- | --- |
| Stack property metadata | Integer MB, e.g. `6144` |
| BIGTOP template | Value already contains a JVM unit, e.g. `6144m` |
| New UI / REST / Blueprint | May write integer MB without a unit |

Any path that writes a plain integer now breaks NameNode/DataNode startup.

## Steps to Reproduce

1. Deploy Ambari 3.1.0 with BIGTOP 3.2.0 or 3.6.0 stack resources.
2. Open **HDFS > Configs > Settings**.
3. Change **NameNode Java heap size** to `6 GB`.
4. Save the configuration and restart HDFS.
5. Inspect the NameNode log:

```bash
tail -20 /var/log/hadoop/hdfs/hadoop-hdfs-namenode-<host>.out
```

6. Inspect the generated environment file:

```bash
grep -n 'Xms\|Xmx' /etc/hadoop/conf/hadoop-env.sh
```

Alternatively, reproduce without the UI:

```bash
curl -u admin:admin -H 'X-Requested-By: ambari' -H 'Content-Type: application/json' \
  -X PUT -d '{"Clusters":{"desired_config":[{"type":"hadoop-env","tag":"repro","properties":{"namenode_heapsize":"6144"}}]}}' \
  http://<ambari-host>:8080/api/v1/clusters/<cluster>
```

Then restart HDFS.

## Expected Results

- The generated `hadoop-env.sh` contains `-Xms6144m -Xmx6144m`.
- NameNode starts and HA reports one active and one standby NameNode.
- DataNode and HBase heap changes behave the same way.
- The same value works through UI, REST, and Blueprint paths.

## Actual Results

- The generated file contains `-Xms6144 -Xmx6144`.
- NameNode exits with `Too small maximum heap`.
- HDFS and dependent HBase services remain `INSTALLED`/down.

## Root Cause

1. BIGTOP HDFS/HBase stack templates concatenate heap properties without `m`:

   ```text
   -Xms{{namenode_heapsize}} -Xmx{{namenode_heapsize}}
   ```

2. The property metadata describes the value as integer MB.
3. The new UI's `addM()` only normalizes string values; numeric values bypass unit conversion.
4. REST/Blueprint clients are not required to append `m`, so the Stack definition is not self-contained.

This is the same class of defect documented in AMBARI-4933:

> Some default stack configuration values need to have "m" appended to them

and in AMBARI-15068:

> HDP 2.3 `namenode_heapsize` / `dtnode_heapsize` defaulted to `1024`, causing 1 KB heaps and JVM startup failure.

HDP did not fix this at the template level; it relies on classic UI / caller-side normalization. That approach is fragile and does not cover REST, Blueprint, or new-UI numeric values.

## Proposed Fix

### Preferred: make the Stack template own the unit

Append `m` in the BIGTOP templates and standardize the Ambari property values to integer MB.

Files:

```text
ambari-server/src/main/resources/stacks/BIGTOP/3.2.0/services/HDFS/configuration/hadoop-env.xml
ambari-server/src/main/resources/stacks/BIGTOP/3.6.0/services/HDFS/configuration/hadoop-env.xml
ambari-server/src/main/resources/stacks/BIGTOP/3.2.0/services/HBASE/configuration/hbase-env.xml
```

HDFS changes:

```diff
- HADOOP_NAMENODE_INIT_HEAPSIZE="-Xms{{namenode_heapsize}}"
+ HADOOP_NAMENODE_INIT_HEAPSIZE="-Xms{{namenode_heapsize}}m"

- -Xms{{namenode_heapsize}} -Xmx{{namenode_heapsize}}
+ -Xms{{namenode_heapsize}}m -Xmx{{namenode_heapsize}}m

- ${HADOOP_NAMENODE_INIT_HEAPSIZE} -Xmx{{namenode_heapsize}}
+ ${HADOOP_NAMENODE_INIT_HEAPSIZE} -Xmx{{namenode_heapsize}}m

- -Xmx{{dtnode_heapsize}}
+ -Xmx{{dtnode_heapsize}}m
```

HBase changes:

```diff
- -Xmx{{master_heapsize}}
+ -Xmx{{master_heapsize}}m

- -Xms{{regionserver_heapsize}} -Xmx{{regionserver_heapsize}}
+ -Xms{{regionserver_heapsize}}m -Xmx{{regionserver_heapsize}}m
```

After the template fix, normalize existing values so that `6144m` does not become `6144mm`:

```text
namenode_heapsize = 6144
dtnode_heapsize = 1024
master_heapsize = 1024
regionserver_heapsize = 1024
```

Also apply the same treatment to any other BIGTOP stack versions that ship these templates (for example 3.3.0/3.4.0 if present).

### Secondary: harden the new UI

Update `addM()` to accept numeric values:

```ts
const addM = (name: string, value: string | number) => {
  const text = String(value);
  return (
    heapsizeRegExp.test(name) &&
    !heapsizeException.includes(name) &&
    !text.endsWith("m")
  );
};
```

This alone is not sufficient, because REST and Blueprint clients can bypass the UI. It should accompany the template fix.

### Validation

Add a deployment/regression check that fails if a generated `hadoop-env.sh` contains a bare heap value:

```bash
grep -E 'Xmx[0-9]+([^m]|$)' /etc/hadoop/conf/hadoop-env.sh && exit 1
```

Then verify:

```bash
hdfs haadmin -getServiceState nn1
hdfs haadmin -getServiceState nn2
curl -o /dev/null -w '%{http_code}\n' http://<namenode>:50070/
```

Expected: one `active`, one `standby`, Web UI 302/200, and HBase starts.

## Workaround

Until the Stack template is fixed:

- Set heap values through the REST API or configuration file with an explicit unit, for example `6144m` or `6g`.
- Do not use the new UI heap slider for NameNode/DataNode/HBase.
- If a cluster is already broken, update the property to `6144m` and restart HDFS.

## Test Plan

1. Fresh BIGTOP 3.2.0/3.6.0 deployment: NameNode starts with default heap.
2. UI sets NameNode heap to 6 GB: generated file contains `-Xmx6144m`; NameNode starts; HA healthy.
3. REST/Blueprint sets `namenode_heapsize=6144`: same result.
4. UI/REST sets DataNode heap: DataNode starts.
5. HBase Master/RegionServer heap change: HBase starts.
6. Existing value `6144m` survives the fix without producing `6144mm`.
7. Regression test fails if a generated heap option lacks `m`.

## References

- [AMBARI-4933: Some default stack configuration values need to have "m" appended to them](https://issues.apache.org/jira/browse/AMBARI-4933)
- [AMBARI-15068: [HDP 2.3] hadoop-env advance config has Java Heap size bug](https://issues.apache.org/jira/browse/AMBARI-15068)
- [Apache Ambari BIGTOP 3.2.0 hadoop-env.xml](https://github.com/apache/ambari/blob/trunk/ambari-server/src/main/resources/stacks/BIGTOP/3.2.0/services/HDFS/configuration/hadoop-env.xml)
- [Apache Ambari BIGTOP 3.6.0 hadoop-env.xml](https://github.com/apache/ambari/blob/trunk/ambari-server/src/main/resources/stacks/BIGTOP/3.6.0/services/HDFS/configuration/hadoop-env.xml)
- [Fork branch ambari-3.1.0-bigtop-3.6.0](https://github.com/itongxiaojun/ambari/tree/ambari-3.1.0-bigtop-3.6.0)
- [New UI config saver](https://github.com/itongxiaojun/ambari/blob/ambari-3.1.0-bigtop-3.6.0/ambari-web/latest/src/hooks/useConfigSaver.tsx)
- [Classic UI config saver](https://github.com/apache/ambari/blob/branch-2.7/ambari-web/app/mixins/common/configs/configs_saver.js)

## Attachments to collect before filing

- `hadoop-env.sh` from the broken NameNode.
- `hadoop-hdfs-namenode-<host>.out` and `.log` showing `Too small maximum heap`.
- Ambari configuration version containing `namenode_heapsize=6144`.
- `hdfs haadmin -getServiceState nn1/nn2` output after the workaround.
