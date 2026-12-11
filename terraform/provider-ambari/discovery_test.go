package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

func testClient(t *testing.T, handler http.Handler) (*schema.Provider, interface{}) {
	t.Helper()
	server := httptest.NewServer(handler)
	t.Cleanup(server.Close)
	p := provider()
	config := schema.TestResourceDataRaw(t, p.Schema, map[string]interface{}{
		"api_url": server.URL, "login": "test", "password": "secret",
	})
	meta, diagnostics := configure(context.Background(), config)
	if diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	return p, meta
}

func requireAuth(t *testing.T) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, password, ok := r.BasicAuth()
		if !ok || user != "test" || password != "secret" || r.Header.Get("X-Requested-By") == "" {
			t.Error("missing Ambari authentication or CSRF header")
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		if accept := r.Header.Get("Accept"); accept != "application/json, */*" {
			t.Errorf("unexpected Accept header %q", accept)
		}
	}
}

func TestStacksDataSource(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		switch r.URL.Path {
		case "/api/v1/stacks":
			_, _ = w.Write([]byte(`{"items":[{"Stacks":{"stack_name":"BIGTOP"}}]}`))
		case "/api/v1/stacks/BIGTOP/versions":
			_, _ = w.Write([]byte(`{"items":[{"Versions":{"stack_version":"3.3.0"}},{"Versions":{"stack_version":"3.2.0"}}]}`))
		default:
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	p := provider()
	resource := p.DataSourcesMap["ambari_stacks"]
	d := schema.TestResourceDataRaw(t, resource.Schema, nil)
	if diagnostics := resource.ReadContext(context.Background(), d, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	stacks := d.Get("stacks").([]interface{})
	if len(stacks) != 1 {
		t.Fatalf("expected one stack, got %v", stacks)
	}
	stack := stacks[0].(map[string]interface{})
	if stack["name"] != "BIGTOP" {
		t.Fatalf("unexpected stack name %v", stack["name"])
	}
	versions := stack["versions"].([]interface{})
	if len(versions) != 2 || versions[0] != "3.2.0" || versions[1] != "3.3.0" {
		t.Fatalf("expected sorted versions, got %v", versions)
	}
}

func TestRepositoryVersionsDataSource(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		switch r.URL.Path {
		case "/api/v1/stacks/BIGTOP/versions/3.3.0/repository_versions":
			_, _ = w.Write([]byte(`{"items":[{"RepositoryVersions":{"id":2,"stack_name":"BIGTOP","stack_version":"3.3.0"}},{"RepositoryVersions":{"id":1,"stack_name":"BIGTOP","stack_version":"3.3.0"}}]}`))
		case "/api/v1/stacks/BIGTOP/versions/3.3.0/repository_versions/1":
			_, _ = w.Write([]byte(`{"RepositoryVersions":{"id":1,"display_name":"BIGTOP-3.3.0","repository_version":"3.3.0"}}`))
		case "/api/v1/stacks/BIGTOP/versions/3.3.0/repository_versions/2":
			_, _ = w.Write([]byte(`{"RepositoryVersions":{"id":2,"display_name":"BIGTOP-3.3.1","repository_version":"3.3.1"}}`))
		default:
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	p := provider()
	resource := p.DataSourcesMap["ambari_repository_versions"]
	d := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"stack_name": "BIGTOP", "stack_version": "3.3.0",
	})
	if diagnostics := resource.ReadContext(context.Background(), d, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	versions := d.Get("repository_versions").([]interface{})
	if len(versions) != 2 {
		t.Fatalf("expected two repository versions, got %v", versions)
	}
	first := versions[0].(map[string]interface{})
	if first["id"] != "1" || first["display_name"] != "BIGTOP-3.3.0" || first["version"] != "3.3.0" {
		t.Fatalf("unexpected first repository version %v", first)
	}
}

func TestStackVersionsDataSource(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		if r.URL.Path != "/api/v1/clusters/lab/stack_versions" {
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
			return
		}
		_, _ = w.Write([]byte(`{"items":[{"ClusterStackVersions":{"cluster_name":"lab","id":1,"repository_version":1,"stack":"BIGTOP","version":"3.3.0","state":"CURRENT","supports_revert":true,"host_states":{"CURRENT":["worker1"],"OUT_OF_SYNC":[]}}}]}`))
	}))

	p := provider()
	resource := p.DataSourcesMap["ambari_stack_versions"]
	d := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{"cluster_name": "lab"})
	if diagnostics := resource.ReadContext(context.Background(), d, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	versions := d.Get("stack_versions").([]interface{})
	if len(versions) != 1 {
		t.Fatalf("expected one stack version, got %v", versions)
	}
	version := versions[0].(map[string]interface{})
	if version["state"] != "CURRENT" || version["repository_version"] != "1" || version["supports_revert"] != true {
		t.Fatalf("unexpected stack version %v", version)
	}
	hostStates := version["host_states"].([]interface{})
	if len(hostStates) != 2 {
		t.Fatalf("expected two host state groups, got %v", hostStates)
	}
	current := hostStates[0].(map[string]interface{})
	hosts := current["hosts"].([]interface{})
	if current["state"] != "CURRENT" || len(hosts) != 1 || hosts[0] != "worker1" {
		t.Fatalf("unexpected host states %v", hostStates)
	}
}

func TestHostsAndServicesDataSources(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		switch r.URL.Path {
		case "/api/v1/clusters/lab/hosts":
			_, _ = w.Write([]byte(`{"items":[{"Hosts":{"host_name":"worker2","ip":"10.0.0.2","rack_info":"/default-rack","host_state":"HEALTHY","host_status":"HEALTHY","maintenance_state":"OFF"}},{"Hosts":{"host_name":"worker1","ip":"10.0.0.1","rack_info":"/default-rack","host_state":"HEALTHY","host_status":"ALERT","maintenance_state":"ON"}}]}`))
		case "/api/v1/clusters/lab/services":
			_, _ = w.Write([]byte(`{"items":[{"ServiceInfo":{"service_name":"HDFS","state":"STARTED"}},{"ServiceInfo":{"service_name":"HBASE","state":"INSTALLED"}}]}`))
		default:
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	p := provider()
	hostsResource := p.DataSourcesMap["ambari_hosts"]
	hostsData := schema.TestResourceDataRaw(t, hostsResource.Schema, map[string]interface{}{"cluster_name": "lab"})
	if diagnostics := hostsResource.ReadContext(context.Background(), hostsData, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	hosts := hostsData.Get("hosts").([]interface{})
	if len(hosts) != 2 {
		t.Fatalf("expected two hosts, got %v", hosts)
	}
	first := hosts[0].(map[string]interface{})
	if first["host_name"] != "worker1" || first["maintenance_state"] != "ON" {
		t.Fatalf("unexpected first host %v", first)
	}

	servicesResource := p.DataSourcesMap["ambari_services"]
	servicesData := schema.TestResourceDataRaw(t, servicesResource.Schema, map[string]interface{}{"cluster_name": "lab"})
	if diagnostics := servicesResource.ReadContext(context.Background(), servicesData, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	services := servicesData.Get("services").([]interface{})
	if len(services) != 2 {
		t.Fatalf("expected two services, got %v", services)
	}
	head := services[0].(map[string]interface{})
	if head["service_name"] != "HBASE" || head["state"] != "INSTALLED" {
		t.Fatalf("unexpected first service %v", head)
	}
}

func TestDiscoveryDataSourceMissingCluster(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		w.WriteHeader(http.StatusNotFound)
	}))

	p := provider()
	resource := p.DataSourcesMap["ambari_hosts"]
	d := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{"cluster_name": "missing"})
	if diagnostics := resource.ReadContext(context.Background(), d, meta); !diagnostics.HasError() {
		t.Fatal("missing cluster should return an error")
	}
}
