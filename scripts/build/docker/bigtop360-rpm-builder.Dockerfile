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
      python3.11 python3.11-devel python3.11-pip \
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


# ---- Spark 3.5.8 要求 Maven >= 3.9.6；el8 的 maven 3.5.4 / 之前装的 3.8.6 都不满足 ----
RUN set -eux; \
    for u in \
        https://repo.huaweicloud.com/apache/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz \
        https://archive.apache.org/dist/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz; do \
      curl -fsSL --retry 5 --connect-timeout 30 -o /tmp/maven399.tar.gz "$u" && break; \
      echo "maven 3.9.9 download failed: $u"; \
    done; \
    test -s /tmp/maven399.tar.gz; \
    tar -xzf /tmp/maven399.tar.gz -C /usr/local; \
    ln -sfn /usr/local/apache-maven-3.9.9 /usr/local/maven; \
    rm -f /tmp/maven399.tar.gz; \
    /usr/local/maven/bin/mvn -v | head -1


# ---- Hadoop do-component-build 的 shelldocs 需要 Apache Yetus 0.14.0 ----
# hadoop 的 dev-support/bin/yetus-wrapper 把下载地址硬编码为
#   https://archive.apache.org/dist/yetus/${HADOOP_YETUS_VERSION}/
# 容器运行期出不了外网（对外 HTTPS 只报 PKIX 校验失败），于是
#   mvn site site:stage -> exec (shelldocs) 直接挂掉：
#   ERROR: yetus-dl: unable to download https://archive.apache.org/dist/yetus/0.14.0//apache-yetus-0.14.0-bin.tar.gz
# 预置到 YETUS_HOME 后 yetus-wrapper 会短路（连 GPG 校验一起跳过），
# 不再需要访问 archive.apache.org / dist.apache.org。
RUN set -eux; \
    for u in \
        https://repo.huaweicloud.com/apache/yetus/0.14.0/apache-yetus-0.14.0-bin.tar.gz \
        http://192.168.100.103:8081/repository/apache-archive/yetus/0.14.0/apache-yetus-0.14.0-bin.tar.gz \
        https://archive.apache.org/dist/yetus/0.14.0/apache-yetus-0.14.0-bin.tar.gz; do \
      curl -fsSL --retry 5 --connect-timeout 30 -o /tmp/yetus.tar.gz "$u" && break; \
      echo "yetus download failed: $u"; \
    done; \
    test -s /tmp/yetus.tar.gz; \
    tar -xzf /tmp/yetus.tar.gz -C /opt; \
    rm -f /tmp/yetus.tar.gz; \
    test -x /opt/apache-yetus-0.14.0/bin/shelldocs; \
    ls /opt/apache-yetus-0.14.0/bin | head -5

ENV YETUS_HOME=/opt/apache-yetus-0.14.0


# ---- SparkR 需要 R（spark 的 do-component-build 带 -Psparkr）----
RUN set -eux; \
    dnf -y install epel-release; \
    dnf -y --setopt=install_weak_deps=False install R R-devel; \
    (R --version | head -1) || echo "R not installed"; \
    dnf clean all && rm -rf /var/cache/dnf


# ---- SparkR vignette 依赖（spark 的 do-component-build 带 -Psparkr，R CMD build 会重建
#      R/pkg/vignettes/sparkr-vignettes.Rmd）----
# 只装 knitr 的镜像上，vignette 重建会失败并拖垮 :spark-rpm：
#   * creating vignettes ... ERROR
#   Error: processing vignette 'sparkr-vignettes.Rmd' failed with diagnostics:
#   there is no package called 'rmarkdown'
#   Error in eval(x, envir = envir) : object 'EVAL_CHUNK' not found
# 后一条是连带报错：EVAL_CHUNK 由 vignette 第一个 chunk 定义，rmarkdown 引擎起不来就一路未定义，
# 与 knitr 版本无关（knitr 1.52 / evaluate 1.0.5 实测可通过）。
# 因此需要装齐：
#   - rmarkdown：vignette 声明的是 knitr::rmarkdown 引擎
#   - pandoc   ：rmarkdown::html_vignette 渲染必需（R 包不自带）
#   - e1071    ：vignette 里用 e1071::skewness，缺了会在 Spark R worker 里报
#                requireNamespace("e1071", quietly = TRUE) is not TRUE
RUN set -eux; \
    Rscript -e 'options(repos=c(CRAN="https://mirrors.tuna.tsinghua.edu.cn/CRAN/")); install.packages(c("rmarkdown","e1071"), Ncpus=8)'; \
    curl -fsSL --retry 5 --connect-timeout 30 -o /tmp/pandoc.tgz \
      https://github.com/jgm/pandoc/releases/download/3.1.11/pandoc-3.1.11-linux-amd64.tar.gz; \
    tar -xzf /tmp/pandoc.tgz -C /tmp; \
    install -m 0755 /tmp/pandoc-3.1.11/bin/pandoc /usr/local/bin/pandoc; \
    rm -rf /tmp/pandoc.tgz /tmp/pandoc-3.1.11; \
    Rscript -e 'stopifnot(requireNamespace("rmarkdown", quietly=TRUE), requireNamespace("e1071", quietly=TRUE)); for (p in c("knitr","rmarkdown","e1071")) cat(p, as.character(packageVersion(p)), "\\n")'; \
    pandoc --version | head -1

# ---- Gradle 插件离线仓库 ----
# CI 环境访问不了 Gradle Plugin Portal（plugins.gradle.org），而 bigtop 的 build.gradle 用了
#   de.undercouch.download 4.1.2 / org.nosphere.apache.rat 0.6.0
# 这两个插件（含 marker pom）放在镜像内的 file:// 仓库里；init 脚本让插件解析优先走本地仓库，
# 项目依赖优先走 Nexus（maven-public），避免在无外网环境下 :solr-rpm 之类任务卡在插件解析。
COPY assets/gradle-plugin-repo /opt/gradle-plugin-repo
COPY assets/gradle-plugin-repo/ci-gradle-mirror.gradle /root/.gradle/init.d/zz-ci-gradle-mirror.gradle

# ---- Ant + Ivy（solr 等用 ant/ivy 组装的组件）----
# 镜像里的 ant 是 RHEL 发行版布局（rpm_mode），它的 classpath 来自 build-classpath + /etc/ant.d，
# 只把 ivy 放到 ANT_HOME/lib 不会被加载，solr 的 create-package 会报
#   "No types or tasks have been defined in this namespace yet" / "Ivy is not available"。
# 按发行版方式装：/usr/share/java/ivy.jar + /etc/ant.d/ivy；再用 ci-ivysettings.xml 把
# Ivy 的 resolver 指到 Nexus（外部 repo1/sonatype/cloudera 在 CI 网络里访问不了）。
COPY assets/ivy-2.4.0.jar /usr/share/java/ivy.jar
RUN echo ivy > /etc/ant.d/ivy
COPY assets/ci-ivysettings.xml /opt/ci/ivysettings.xml

CMD ["/bin/bash"]
