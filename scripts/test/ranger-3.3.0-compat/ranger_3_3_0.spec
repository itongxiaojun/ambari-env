Name:           ranger_3_3_0
Version:        2.8.0
Release:        2.el8
Summary:        BIGTOP 3.3.0 stack compatibility shims for Ranger 2.8.0
License:        Apache-2.0
BuildArch:      noarch
AutoReqProv:    no

%global stack_lib /usr/bigtop/3.3.0/usr/lib
%global real_lib  /usr/bigtop/3.6.0/usr/lib

%description
Compatibility packages that let the BIGTOP 3.3.0 Ambari stack install Ranger from
the Bigtop 3.6.0 build. Package names match ranger_3_3_0-*, content comes from
ranger_3_6_0-*, and /usr/bigtop/3.3.0/usr/lib/ranger-* are symlinks into it so
Ambari's distro-select (which pins the cluster stack version 3.3.0) resolves.

%package admin
Summary:        Ranger Admin (compat shim for ranger_3_6_0-admin)
Requires:       ranger_3_6_0-admin
%description admin
Shim package that pulls ranger_3_6_0-admin and exposes it at the 3.3.0 stack path.

%package usersync
Summary:        Ranger Usersync (compat shim for ranger_3_6_0-usersync)
Requires:       ranger_3_6_0-usersync
%description usersync
Shim package that pulls ranger_3_6_0-usersync and exposes it at the 3.3.0 stack path.

%package tagsync
Summary:        Ranger Tagsync (compat shim for ranger_3_6_0-tagsync)
Requires:       ranger_3_6_0-tagsync
%description tagsync
Shim package that pulls ranger_3_6_0-tagsync and exposes it at the 3.3.0 stack path.

%prep
%build
%install
mkdir -p %{buildroot}%{stack_lib}
ln -s %{real_lib}/ranger-admin    %{buildroot}%{stack_lib}/ranger-admin
ln -s %{real_lib}/ranger-usersync %{buildroot}%{stack_lib}/ranger-usersync
ln -s %{real_lib}/ranger-tagsync  %{buildroot}%{stack_lib}/ranger-tagsync

%files admin
%{stack_lib}/ranger-admin

%files usersync
%{stack_lib}/ranger-usersync

%files tagsync
%{stack_lib}/ranger-tagsync
