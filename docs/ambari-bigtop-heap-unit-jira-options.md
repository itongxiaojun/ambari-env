# JIRA: BIGTOP stack heap properties are written without JVM units and break NameNode/DataNode startup

| Field | Value |
| --- | --- |
| **Project** | Ambari |
| **Type** | Bug |
| **Priority** | Critical |
| **Affects Version/s** | 3.1.0, trunk |
| **Components** | stacks/BIGTOP, ambari-server, ambari-web |
| **Labels** | bigtop, hdfs, hbase, heap, startup, configuration |
| **Related** | AMBARI-4933, AMBARI-15068 |

## Summary

BIGTOP `hadoop-env.xml` and `hbase-env.xml` insert heap properties into JVM options without a unit. When an integer MB value such as `6144` is stored through the new Ambari UI, a direct REST config update, or a Blueprint, the generated `hadoop-env.sh` contains:

```text
-Xms6144 -Xmx6144
```

The JVM interprets this as 6144 bytes and fails:

```text
Error occurred during initialization of VM
Too small maximum heap
```

This prevents NameNode and DataNode startup and exposes the same risk for HBase Master/RegionServer.

## Observed Reproduction

1. Ambari 3.1.0, BIGTOP 3.2.0/3.6.0 stack resources.
2. Set **HDFS > Configs > NameNode Java heap size** to 6 GB.
3. Ambari persists `hadoop-env/namenode_heapsize = 6144`.
4. Restart HDFS.
5. NameNode `.out` log shows `Too small maximum heap`; the generated file contains `-Xms6144 -Xmx6144`.
6. Setting the value to `6144m` and restarting HDFS works: `-Xms6144m -Xmx6144m`.

The same pattern exists in BIGTOP HDFS/HBase templates for `dtnode_heapsize`, `master_heapsize`, and `regionserver_heapsize`.

## Root Cause

1. BIGTOP stack templates concatenate the property without `m`:

   ```text
   -Xms{{namenode_heapsize}} -Xmx{{namenode_heapsize}}
   ```

2. Stack metadata describes the property as integer MB.
3. The new UI’s `addM()` only appends `m` when the value is a string; numeric slider values bypass the conversion.
4. Direct REST config updates do not run the Blueprint `UnitUpdater`.
5. Blueprint cluster creation only normalizes the fixed `UnitValidatedProperty.ALL` list, and only on the create path.
6. The BIGTOP default values are also plain integers, so a fresh cluster can hit the same problem.

This is a recurrence of AMBARI-4933 and is equivalent to the HDP 2.3 regression in AMBARI-15068.

## Current Behavior by Path

| Path | Current handling | Result |
| --- | --- | --- |
| Blueprint cluster creation | `UnitUpdater` appends the stack unit for listed properties | Partially normalized |
| Blueprint definition save/export | Raw value is kept | Still caller-dependent |
| Direct REST config update | No unit normalization | Broken if value has no unit |
| New Ambari UI | `addM()` exists but is bypassed for numeric values | Broken in observed case |
| BIGTOP stack default | Plain integer | Broken unless caller adds `m` |

## Solution Options

The community can choose one of the following approaches. Options are not mutually exclusive.

### Option A — Make the Stack template own the unit (recommended root fix)

Append the JVM unit in the BIGTOP templates and standardize Ambari values to integer MB.

Files:

```text
ambari-server/src/main/resources/stacks/BIGTOP/3.2.0/services/HDFS/configuration/hadoop-env.xml
ambari-server/src/main/resources/stacks/BIGTOP/3.6.0/services/HDFS/configuration/hadoop-env.xml
ambari-server/src/main/resources/stacks/BIGTOP/3.2.0/services/HBASE/configuration/hbase-env.xml
```

HDFS:

```diff
- HADOOP_NAMENODE_INIT_HEAPSIZE="-Xms{{namenode_heapsize}}"
+ HADOOP_NAMENODE_INIT_HEAPSIZE="-Xms{{namenode_heapsize}}m"

- -Xms{{namenode_heapsize}} -Xmx{{namenode_heapsize}}
+ -Xms{{namenode_heapsize}}m -Xmx{{namenode_heapsize}}m

- -Xmx{{dtnode_heapsize}}
+ -Xmx{{dtnode_heapsize}}m
```

HBase:

```diff
- -Xmx{{master_heapsize}}
+ -Xmx{{master_heapsize}}m

- -Xms{{regionserver_heapsize}} -Xmx{{regionserver_heapsize}}
+ -Xms{{regionserver_heapsize}}m -Xmx{{regionserver_heapsize}}m
```

Normalize existing values so `6144m` does not become `6144mm`.

**Pros:** fixes UI, REST, Blueprint, defaults, and future clients; Stack definition becomes self-contained.  
**Cons:** requires patching every BIGTOP stack version and rebuilding RPMs/images; needs one-time value normalization.  
**Risk:** medium, because it changes generated JVM options for all BIGTOP clusters.

### Option B — Normalize at the Ambari server config layer

Extend the existing `UnitUpdater`/`UnitValidator` mechanism to all config-update entry points (`ConfigurationResourceProvider`, cluster config updates, config groups), not only Blueprint cluster creation.

- Read the unit from stack property metadata.
- Append `m` for MB, `g` for GB, or reject unsupported units.
- Keep the templates unchanged.

**Pros:** central fix; covers REST, UI, and Blueprint; can be applied without rebuilding every stack; reuses existing AMBARI-4933 code.  
**Cons:** server must know every heap property and stack version; templates remain invalid if bypassed; requires careful handling of values that already carry a unit; more Java code and tests.  
**Risk:** medium, because config updates are a broad, high-traffic path.

### Option C — Fix the clients only (short-term workaround)

- Update the new UI `addM()` to accept `string | number`.
- Require REST/Blueprint clients to send `6144m` or `6g`.
- Document the unit contract.

**Pros:** smallest code change; matches the classic UI behavior; no Stack template changes.  
**Cons:** not enforceable; direct REST users and old Blueprints still break; default values still wrong; repeats the AMBARI-4933 problem.  
**Risk:** low code risk, high recurrence risk.  
**Recommendation:** acceptable only as an immediate UI hotfix, not as the final fix.

### Option D — Make heap properties explicit unit-bearing strings

Change the stack property definitions from `int` MB to validated strings with an explicit unit, and make the template consume the value as-is.

- Default: `1024m`.
- UI uses a text/regex field instead of a bare numeric slider.
- API validation rejects values without a recognized unit.

**Pros:** clearest data model; no hidden conversion; works for all clients.  
**Cons:** larger UI/API compatibility change; breaks existing automation that sends integers; migration effort.  
**Risk:** high for compatibility, best as a long-term design.

## Recommendation

1. **Implement Option A** as the root fix.
2. **Implement Option B** as defense-in-depth so direct REST/config updates cannot regress.
3. **Apply Option C immediately** (new UI numeric handling) as a short-term mitigation.
4. Consider **Option D** only as a future schema redesign.

A combined A+B+C fix gives:

- correct templates;
- server-side protection for all entry points;
- correct UI behavior;
- compatibility with existing Blueprints that already send `1024m`.

## Acceptance Criteria

- UI sets NameNode heap to 6 GB: generated file contains `-Xmx6144m`; NameNode starts; HA reports one active and one standby.
- Direct REST writes `6144`: generated file contains `-Xmx6144m`; NameNode starts.
- Blueprint writes `6144`: same result.
- DataNode and HBase heap changes start successfully.
- Existing value `6144m` remains valid and does not become `6144mm`.
- A regression test fails if a generated `hadoop-env.sh` contains a bare `-Xmx<number>`.

## Workaround

Until a fix is selected:

- Write `6144m` or `6g` through REST/API.
- Avoid the new UI heap slider.
- For a broken cluster, set `namenode_heapsize=6144m` and restart HDFS.

## References

- [AMBARI-4933](https://issues.apache.org/jira/browse/AMBARI-4933)
- [AMBARI-15068](https://issues.apache.org/jira/browse/AMBARI-15068)
- [BIGTOP 3.2.0 hadoop-env.xml](https://github.com/apache/ambari/blob/trunk/ambari-server/src/main/resources/stacks/BIGTOP/3.2.0/services/HDFS/configuration/hadoop-env.xml)
- [BIGTOP 3.6.0 hadoop-env.xml](https://github.com/apache/ambari/blob/trunk/ambari-server/src/main/resources/stacks/BIGTOP/3.6.0/services/HDFS/configuration/hadoop-env.xml)
- [UnitUpdater.java](https://github.com/itongxiaojun/ambari/blob/ambari-3.1.0-bigtop-3.6.0/ambari-server/src/main/java/org/apache/ambari/server/controller/internal/UnitUpdater.java)
- [UnitValidatedProperty.java](https://github.com/itongxiaojun/ambari/blob/ambari-3.1.0-bigtop-3.6.0/ambari-server/src/main/java/org/apache/ambari/server/topology/validators/UnitValidatedProperty.java)
