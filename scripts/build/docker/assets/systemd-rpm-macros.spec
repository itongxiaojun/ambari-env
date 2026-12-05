Name:           systemd-rpm-macros
Version:        239
Release:        1
Summary:        el8 compatibility shim (el9 package name; el8 systemd ships the macros)
License:        LGPLv2+
BuildArch:      noarch
Provides:       systemd-rpm-macros = 239-1
%description
el8 compatibility shim for the el9 package name systemd-rpm-macros. Bigtop 3.6.0 的
zookeeper.spec 里有 `BuildRequires: systemd-rpm-macros`，该包名只在 el9 存在。
%files
%changelog
