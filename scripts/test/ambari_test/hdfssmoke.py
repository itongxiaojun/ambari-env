"""HDFS 原生冒烟：绕过 Bigtop 的启动脚本，直接以显式 classpath 跑 NameNode/DataNode。

存在意义：`hadoop version` 失败时，需要区分两种可能——
  A. jar/类本身坏了；
  B. jar 是好的，只是 launcher 的 classpath 布局假设（share/hadoop/**）与包内布局不符。
本模块给出 B 的判定证据：能 format、能起 NN/DN、能 put 后读回。

注意：这是「绕过包装脚本」的验证，不能替代 Ambari 集群测试；
它只回答「编译产物里的类与依赖是否可用」。
"""

from __future__ import annotations

from ambari_test.runner import Runner

_MARK = "===REDOOP-HDFS==="

_SCRIPT = r"""
set -e
H={prefix}/usr/lib
CONF=/tmp/redoop-conf; rm -rf $CONF /tmp/redoop-hdfs; mkdir -p $CONF /tmp/redoop-hdfs
cat > $CONF/core-site.xml <<EOF
<configuration>
<property><name>fs.defaultFS</name><value>hdfs://127.0.0.1:8020</value></property>
<property><name>hadoop.tmp.dir</name><value>/tmp/redoop-hdfs</value></property>
</configuration>
EOF
cat > $CONF/hdfs-site.xml <<EOF
<configuration>
<property><name>dfs.namenode.name.dir</name><value>file:///tmp/redoop-hdfs/nn</value></property>
<property><name>dfs.datanode.data.dir</name><value>file:///tmp/redoop-hdfs/dn</value></property>
<property><name>dfs.replication</name><value>1</value></property>
<property><name>dfs.namenode.rpc-address</name><value>127.0.0.1:8020</value></property>
<property><name>dfs.datanode.address</name><value>127.0.0.1:9866</value></property>
<property><name>dfs.datanode.http.address</name><value>127.0.0.1:9864</value></property>
<property><name>dfs.permissions.enabled</name><value>false</value></property>
</configuration>
EOF
CP=$(find $H -name '*.jar' | tr '\n' ':')$CONF
HOME_DIR={prefix}/usr/lib/hadoop
echo "{mark} jars=$(find $H -name '*.jar' | wc -l)"
if java -cp $CP -Dhadoop.home.dir=$HOME_DIR org.apache.hadoop.hdfs.server.namenode.NameNode -format -nonInteractive > /tmp/redoop-fmt.log 2>&1; then
  echo "{mark} format=OK"
else
  echo "{mark} format=FAIL"; tail -5 /tmp/redoop-fmt.log; exit 1
fi
nohup java -cp $CP -Dhadoop.home.dir=$HOME_DIR org.apache.hadoop.hdfs.server.namenode.NameNode > /tmp/redoop-nn.log 2>&1 &
sleep 12
nohup java -cp $CP -Dhadoop.home.dir=$HOME_DIR org.apache.hadoop.hdfs.server.datanode.DataNode > /tmp/redoop-dn.log 2>&1 &
sleep 15
echo redoop-e2e > /tmp/redoop-probe.txt
java -cp $CP org.apache.hadoop.fs.FsShell -mkdir -p /redoop-test >/dev/null 2>&1 || true
java -cp $CP org.apache.hadoop.fs.FsShell -put -f /tmp/redoop-probe.txt /redoop-test/probe.txt >/dev/null 2>&1 || true
CAT=$(java -cp $CP org.apache.hadoop.fs.FsShell -cat /redoop-test/probe.txt 2>/dev/null | grep -v WARN | tr -d '\r' | tail -1)
LS=$(java -cp $CP org.apache.hadoop.fs.FsShell -ls /redoop-test 2>/dev/null | grep -v WARN | tail -1)
echo "{mark} cat=$CAT"
echo "{mark} ls=$LS"
"""


def run_hdfs_smoke(runner: Runner, container: str, prefix: str, timeout: int = 900) -> dict:
    """在已装好 rpm 的容器里执行 HDFS 冒烟，返回结构化结果。"""
    command = _SCRIPT.format(prefix=prefix, mark=_MARK)
    proc = runner.run(
        ["docker", "exec", container, "bash", "-lc", command], timeout=timeout
    )
    output = proc.stdout + proc.stderr
    fields: dict[str, str] = {}
    for line in output.splitlines():
        if _MARK in line and "=" in line:
            _, _, payload = line.partition(_MARK)
            payload = payload.strip()
            if "=" in payload:
                key, _, value = payload.partition("=")
                fields[key.strip()] = value.strip()

    cat_value = fields.get("cat", "")
    ls_value = fields.get("ls", "")
    checks = [
        {
            "name": "hdfs.format",
            "ok": fields.get("format") == "OK",
            "output": fields.get("format", "missing"),
        },
        {
            "name": "hdfs.put-get",
            "ok": cat_value == "redoop-e2e",
            "output": cat_value or "空",
        },
        {
            "name": "hdfs.listing",
            "ok": bool(ls_value) and "probe.txt" in ls_value,
            "output": ls_value or "空",
        },
    ]
    return {
        "container": container,
        "jar_count": fields.get("jars", "?"),
        "checks": checks,
        "ok": all(item["ok"] for item in checks),
        "raw_tail": output.strip().splitlines()[-6:],
    }
