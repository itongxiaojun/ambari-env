# Bigtop 3.6.0 RPM 构建工具链（Rocky Linux 8）
#
# 用途：在 Ubuntu 等非 RPM 主机上，用容器内的 el8 工具链产出 Bigtop 3.6.0 的 rpm 包。
# 说明：Bigtop 的 `-POS=` 只影响 docker/puppet 任务，rpm 打包直接调用容器内的 rpmbuild，
#       因此容器必须是目标发行版（这里用 Rocky 8，对应 Ambari 3.6.0 stack 的 el8 支持）。
#
# 构建：
#   docker build -f bigtop360-rpm-builder.Dockerfile -t bigtop360-rpm-builder:el8 .
#
# 使用：
#   docker run --rm -v <bigtop 源码>:/bigtop -w /bigtop bigtop360-rpm-builder:el8 \
#     gradle --no-daemon -PparentDir=/usr/hdp bigtop-utils-rpm ...

FROM rockylinux/rockylinux:8.10

ENV LANG=en_US.UTF-8 \
    JAVA_HOME=/usr/lib/jvm/java-1.8.0-openjdk \
    PATH=/usr/local/gradle/bin:/usr/local/maven/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin

# 国内镜像 + 关闭 debug/source 仓库，加速 dnf
RUN set -eux; \
    sed -i -e "s|^mirrorlist=|#mirrorlist=|g" \
           -e "s|^#baseurl=http://dl.rockylinux.org/\$contentdir|baseurl=https://mirrors.huaweicloud.com/rockylinux|g" \
           /etc/yum.repos.d/Rocky-*.repo; \
    rm -f /etc/yum.repos.d/Rocky-Debuginfo.repo /etc/yum.repos.d/Rocky-Sources.repo /etc/yum.repos.d/Rocky-Media.repo; \
    dnf -y --setopt=install_weak_deps=False install \
      java-1.8.0-openjdk-devel \
      rpm-build rpmdevtools redhat-rpm-config \
      gcc gcc-c++ make autoconf automake libtool \
      git tar unzip which wget curl findutils gzip xz bzip2 sudo \
      python3 python3-devel python3-pip \
      zlib-devel openssl-devel ncurses-devel \
    && dnf clean all && rm -rf /var/cache/dnf

# Gradle 5.6.4（Bigtop 3.6.0 wrapper 指定版本）
RUN set -eux; \
    curl -fsSL --retry 5 --connect-timeout 30 -o /tmp/gradle.zip \
      https://mirrors.huaweicloud.com/gradle/gradle-5.6.4-bin.zip; \
    unzip -q /tmp/gradle.zip -d /usr/local; \
    ln -sfn /usr/local/gradle-5.6.4 /usr/local/gradle; \
    rm -f /tmp/gradle.zip; \
    gradle --version | head -4


# 组件 rpm 的 BuildRequires 补充依赖。
#  - cppunit-devel 只存在于 powertools/CRB 仓库，需要先启用
#  - systemd-rpm-macros 是 el9 的包名，el8 由 systemd 自身提供宏；用 assets 下的 shim spec 造包满足 BuildRequires
#  - 其余为 hadoop/hive 等重组件常见依赖，逐个安装、失败跳过
COPY assets/systemd-rpm-macros.spec /tmp/systemd-rpm-macros.spec

RUN set -eux; \
    dnf -y install dnf-plugins-core; \
    dnf -y config-manager --set-enabled powertools; \
    dnf -y --setopt=install_weak_deps=False install \
      cppunit-devel systemd ant maven; \
    for p in cmake protobuf-devel protobuf-compiler fuse-devel lzo-devel snappy-devel \
             cyrus-sasl-devel libtirpc-devel libcurl-devel libxml2-devel libzip-devel \
             bzip2-devel ncurses-devel gcc-gfortran autoconf-archive pkgconf m4 \
             sharutils asciidoc xmlto docbook2X dos2unix; do \
      dnf -y --setopt=install_weak_deps=False install "$p" || echo "optional package skipped: $p"; \
    done; \
    rpmbuild -bb --nodeps /tmp/systemd-rpm-macros.spec >/dev/null; \
    dnf -y install /root/rpmbuild/RPMS/noarch/systemd-rpm-macros-239-1.noarch.rpm; \
    dnf clean all && rm -rf /var/cache/dnf /tmp/systemd-rpm-macros.spec


# ---- Hadoop 等重组件所需的 Maven 3.8.6 + 阿里云镜像 ----
# el8 自带 maven 3.5.4 太旧（Hadoop 3.4 要求 3.6+），单独装 3.8.6
COPY assets/maven-settings-aliyun.xml /root/.m2/settings.xml

RUN set -eux; \
    dnf -y --setopt=install_weak_deps=False install \
      fuse fuse-libs snappy-devel zlib-devel bzip2-devel libtirpc-devel \
      cyrus-sasl-devel libcurl-devel jansson-devel || true; \
    for u in \
        https://repo.huaweicloud.com/apache/maven/maven-3/3.8.6/binaries/apache-maven-3.8.6-bin.tar.gz \
        https://archive.apache.org/dist/maven/maven-3/3.8.6/binaries/apache-maven-3.8.6-bin.tar.gz; do \
      curl -fsSL --retry 5 --connect-timeout 30 -o /tmp/maven.tar.gz "$u" && break; \
      echo "maven download failed: $u"; \
    done; \
    test -s /tmp/maven.tar.gz; \
    tar -xzf /tmp/maven.tar.gz -C /usr/local; \
    ln -sfn /usr/local/apache-maven-3.8.6 /usr/local/maven; \
    rm -f /tmp/maven.tar.gz; \
    /usr/local/maven/bin/mvn -v | head -1

ENV PATH=/usr/local/maven/bin:$PATH


# ---- Hadoop native（libhdfspp / fuse_dfs）依赖：Boost >= 1.72 ----
# el8 自带 boost 1.66 太旧，源码编译 1.83 到 /usr/local/boost 并导出 BOOST_ROOT
RUN set -eux; \
    curl -fsSL --retry 5 --connect-timeout 30 -o /tmp/boost.tar.gz \
      https://archives.boost.io/release/1.83.0/source/boost_1_83_0.tar.gz; \
    mkdir -p /tmp/boost && tar -xzf /tmp/boost.tar.gz -C /tmp/boost --strip-components=1; \
    cd /tmp/boost; \
    ./bootstrap.sh --prefix=/usr/local/boost \
      --with-libraries=date_time,filesystem,system,thread,regex,program_options; \
    ./b2 -j"$(nproc)" --with-date_time --with-filesystem --with-system \
         --with-thread --with-regex --with-program_options install >/dev/null; \
    cd /; rm -rf /tmp/boost /tmp/boost.tar.gz; \
    ls /usr/local/boost/lib | head -5

ENV BOOST_ROOT=/usr/local/boost \
    BOOST_LIBRARYDIR=/usr/local/boost/lib


# createrepo_c：发布到 Nexus 时在容器内生成 repodata（避免运行时再装包）
RUN dnf -y --setopt=install_weak_deps=False install createrepo_c && dnf clean all && rm -rf /var/cache/dnf

CMD ["/bin/bash"]
