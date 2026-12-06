# Ambari 3.1.0 / Ambari Plus 3.1.0 构建镜像（Rocky Linux 8）
#
# 包含：JDK 17 + JDK 8、Maven 3.9.9、Node 22（React/经典 Web 基线）、
#       Python 3.9（cp39 ABI）+ Python 3.11（打包脚本解释器）、rpm-build。
#
# 构建：
#   docker build -f ambari310-builder.Dockerfile -t ambari310-rpm-builder:el8 .
#
# 说明：Ambari 3.1.0 的 react/classic 前端通过 frontend-maven-plugin 自行下载对应
#       node/yarn 版本（4.5.0/22.23.1），镜像里的 Node 22 只是提速与兜底。

FROM rockylinux/rockylinux:8

# dnf 走华为云镜像、IPv4 优先，减少构建期网络抖动
RUN set -eux; \
    printf "[main]\ninstallonly_limit=3\nclean_requirements_on_remove=True\nbest=False\nskip_if_unavailable=True\nip_resolve=4\ntimeout=120\nretries=10\nminrate=1k\n" > /etc/dnf/dnf.conf; \
    sed -i -e "s|^mirrorlist=|#mirrorlist=|g" \
           -e "s|^#baseurl=http://dl.rockylinux.org/\$contentdir|baseurl=https://mirrors.huaweicloud.com/rockylinux|g" \
           /etc/yum.repos.d/Rocky-BaseOS.repo /etc/yum.repos.d/Rocky-AppStream.repo /etc/yum.repos.d/Rocky-Extras.repo; \
    rm -f /etc/yum.repos.d/Rocky-Debuginfo.repo /etc/yum.repos.d/Rocky-Sources.repo /etc/yum.repos.d/Rocky-Media.repo; \
    dnf -y --setopt=install_weak_deps=False install \
      curl wget unzip tar which findutils gzip xz \
      gcc gcc-c++ make \
      git \
      java-17-openjdk-devel java-1.8.0-openjdk-devel \
      python39 python39-devel python39-pip \
      python3.11 python3.11-devel python3.11-pip \
      redhat-rpm-config rpm-build \
      jq libffi-devel openssl-devel \
      sudo hostname procps-ng \
    && dnf clean all && rm -rf /var/cache/dnf \
    && ln -sf /usr/bin/python3.9 /usr/local/bin/python3

# Node 22：Ambari 3.1.0 的 React 前端基线（前端插件仍会自行下载 pinned 版本）
RUN set -eux; \
    curl -fsSL --retry 5 --connect-timeout 30 -o /tmp/node.tar.xz \
      https://registry.npmmirror.com/-/binary/node/v22.23.1/node-v22.23.1-linux-x64.tar.xz; \
    tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1; \
    rm -f /tmp/node.tar.xz; \
    node --version; npm --version

# Maven 3.9.9（3.1.0 的 maven 插件链要求新版本；3.6.x 会触发 remote-resources 并发锁问题）
RUN set -eux; \
    curl -fsSL --retry 5 --connect-timeout 30 -o /tmp/maven.tar.gz \
      https://archive.apache.org/dist/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz; \
    tar -xzf /tmp/maven.tar.gz -C /usr/local; \
    ln -sfn /usr/local/apache-maven-3.9.9 /usr/local/maven; \
    rm -f /tmp/maven.tar.gz

RUN npm config set registry https://registry.npmmirror.com --global

ENV JAVA_HOME=/usr/lib/jvm/java-17-openjdk \
    PATH=/usr/local/maven/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=en_US.UTF-8

CMD ["/bin/bash"]
