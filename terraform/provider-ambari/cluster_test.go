package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"

	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

func TestClusterLifecycle(t *testing.T) {
	p := provider()
	if err := p.InternalValidate(); err != nil {
		t.Fatal(err)
	}
	var exists atomic.Bool
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		user, password, ok := r.BasicAuth()
		if !ok || user != "test" || password != "secret" || r.Header.Get("X-Requested-By") == "" {
			t.Error("missing Ambari authentication or CSRF header")
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		if r.URL.Path != "/proxy/api/v1/clusters/lab" {
			t.Errorf("unexpected request path %q", r.URL.Path)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		switch r.Method {
		case http.MethodPost:
			var request clusterResponse
			if err := json.NewDecoder(r.Body).Decode(&request); err != nil || request.Cluster.Version != "BIGTOP-3.6.0" {
				t.Errorf("invalid create payload: %+v, %v", request, err)
				w.WriteHeader(http.StatusBadRequest)
				return
			}
			exists.Store(true)
			w.WriteHeader(http.StatusCreated)
		case http.MethodGet:
			if !exists.Load() {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			_, _ = w.Write([]byte(`{"Clusters":{"cluster_name":"lab","cluster_id":1,"version":"BIGTOP-3.6.0","provisioning_state":"INSTALLED","security_type":"NONE"}}`))
		case http.MethodDelete:
			if !exists.Swap(false) {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			w.WriteHeader(http.StatusNoContent)
		default:
			t.Errorf("unexpected method %s", r.Method)
			w.WriteHeader(http.StatusMethodNotAllowed)
		}
	}))
	defer server.Close()

	ctx := context.Background()
	config := schema.TestResourceDataRaw(t, p.Schema, map[string]interface{}{
		"api_url": server.URL + "/proxy/api/v1/", "login": "test", "password": "secret",
	})
	meta, diagnostics := configure(ctx, config)
	if diagnostics.HasError() {
		t.Fatal(diagnostics)
	}

	resource := p.ResourcesMap["ambari_cluster"]
	state := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"cluster_name": "lab", "version": "BIGTOP-3.6.0",
	})
	if diagnostics := resource.CreateContext(ctx, state, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if state.Id() != "lab" || state.Get("cluster_id") != "1" {
		t.Fatalf("unexpected cluster state: ID=%q, cluster_id=%v", state.Id(), state.Get("cluster_id"))
	}

	source := p.DataSourcesMap["ambari_cluster"]
	lookup := schema.TestResourceDataRaw(t, source.Schema, map[string]interface{}{"cluster_name": "lab"})
	if diagnostics := source.ReadContext(ctx, lookup, meta); diagnostics.HasError() || lookup.Id() != "lab" {
		t.Fatalf("lookup failed: %v", diagnostics)
	}

	imported := schema.TestResourceDataRaw(t, resource.Schema, nil)
	imported.SetId("lab")
	if diagnostics := resource.ReadContext(ctx, imported, meta); diagnostics.HasError() || imported.Get("version") != "BIGTOP-3.6.0" ||
		imported.Get("provisioning_state") != "INSTALLED" || imported.Get("security_type") != "NONE" {
		t.Fatalf("import refresh failed: %v", diagnostics)
	}
	if diagnostics := resource.DeleteContext(ctx, state, meta); diagnostics.HasError() || state.Id() != "" {
		t.Fatalf("delete failed: %v", diagnostics)
	}
	if diagnostics := resource.ReadContext(ctx, imported, meta); diagnostics.HasError() || imported.Id() != "" {
		t.Fatalf("refresh after deletion failed: %v", diagnostics)
	}
	if diagnostics := source.ReadContext(ctx, lookup, meta); !diagnostics.HasError() {
		t.Fatal("missing data source should return an error")
	}
}
