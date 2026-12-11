package main

import (
	"context"
	"encoding/json"
	"net/http"
	"sync"
	"testing"

	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

func TestPrivilegeLifecycle(t *testing.T) {
	handler := requireAuth(t)
	var mu sync.Mutex
	created := false
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		mu.Lock()
		defer mu.Unlock()
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/api/v1/clusters/lab/privileges":
			var payload struct {
				PrivilegeInfo struct {
					PermissionName string `json:"permission_name"`
					PrincipalName  string `json:"principal_name"`
					PrincipalType  string `json:"principal_type"`
				} `json:"PrivilegeInfo"`
			}
			if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
				t.Errorf("invalid create payload: %v", err)
				w.WriteHeader(http.StatusBadRequest)
				return
			}
			if payload.PrivilegeInfo.PermissionName != "CLUSTER.USER" ||
				payload.PrivilegeInfo.PrincipalName != "alice" ||
				payload.PrivilegeInfo.PrincipalType != "USER" {
				t.Errorf("unexpected create payload %+v", payload)
				w.WriteHeader(http.StatusBadRequest)
				return
			}
			created = true
			w.WriteHeader(http.StatusCreated)
			_, _ = w.Write([]byte(`{"PrivilegeInfo":{"cluster_name":"lab","permission_label":"Cluster User","permission_name":"CLUSTER.USER","principal_name":"alice","principal_type":"USER","privilege_id":7}}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab/privileges/7":
			if !created {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			_, _ = w.Write([]byte(`{"PrivilegeInfo":{"cluster_name":"lab","permission_label":"Cluster User","permission_name":"CLUSTER.USER","principal_name":"alice","principal_type":"USER","privilege_id":7}}`))
		case r.Method == http.MethodDelete && r.URL.Path == "/api/v1/clusters/lab/privileges/7":
			if !created {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			created = false
			w.WriteHeader(http.StatusNoContent)
		default:
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	p := provider()
	resource := p.ResourcesMap["ambari_privilege"]
	state := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"cluster_name":    "lab",
		"principal_name":  "alice",
		"principal_type":  "USER",
		"permission_name": "CLUSTER.USER",
	})
	if diagnostics := resource.CreateContext(context.Background(), state, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if state.Id() != "lab/7" || state.Get("privilege_id") != "7" || state.Get("permission_label") != "Cluster User" {
		t.Fatalf("unexpected privilege state: ID=%q, privilege_id=%v, permission_label=%v",
			state.Id(), state.Get("privilege_id"), state.Get("permission_label"))
	}

	imported := schema.TestResourceDataRaw(t, resource.Schema, nil)
	imported.SetId("lab/7")
	if diagnostics := resource.ReadContext(context.Background(), imported, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if imported.Get("cluster_name") != "lab" || imported.Get("principal_name") != "alice" {
		t.Fatalf("import refresh did not restore binding: %v %v", imported.Get("cluster_name"), imported.Get("principal_name"))
	}

	if diagnostics := resource.DeleteContext(context.Background(), state, meta); diagnostics.HasError() || state.Id() != "" {
		t.Fatalf("delete failed: %v", diagnostics)
	}
	if diagnostics := resource.ReadContext(context.Background(), imported, meta); diagnostics.HasError() || imported.Id() != "" {
		t.Fatalf("refresh after deletion failed: %v", diagnostics)
	}
}

func TestPrivilegeCreateWithoutIDInResponse(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/api/v1/clusters/lab/privileges":
			w.WriteHeader(http.StatusCreated)
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab/privileges":
			if got := r.URL.Query().Get("fields"); got != "PrivilegeInfo/*" {
				t.Errorf("fallback lookup must request full privilege fields, got %q", got)
			}
			_, _ = w.Write([]byte(`{"items":[{"PrivilegeInfo":{"cluster_name":"lab","permission_name":"CLUSTER.USER","principal_name":"bob","principal_type":"USER","privilege_id":11}}]}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab/privileges/11":
			_, _ = w.Write([]byte(`{"PrivilegeInfo":{"cluster_name":"lab","permission_label":"Cluster User","permission_name":"CLUSTER.USER","principal_name":"bob","principal_type":"USER","privilege_id":11}}`))
		default:
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	resource := provider().ResourcesMap["ambari_privilege"]
	state := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"cluster_name":    "lab",
		"principal_name":  "bob",
		"principal_type":  "USER",
		"permission_name": "CLUSTER.USER",
	})
	if diagnostics := resource.CreateContext(context.Background(), state, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if state.Id() != "lab/11" {
		t.Fatalf("expected fallback lookup to set ID lab/11, got %q", state.Id())
	}
}

func TestParsePrivilegeID(t *testing.T) {
	tests := map[string]struct {
		id      string
		cluster string
		number  int64
		ok      bool
	}{
		"valid":           {"lab/7", "lab", 7, true},
		"missing number":  {"lab/", "", 0, false},
		"missing cluster": {"/7", "", 0, false},
		"slash in name":   {"lab/7/8", "", 0, false},
		"zero":            {"lab/0", "", 0, false},
	}
	for name, test := range tests {
		cluster, number, err := parsePrivilegeID(test.id)
		if test.ok && (err != nil || cluster != test.cluster || number != test.number) {
			t.Errorf("%s: unexpected result %q %d %v", name, cluster, number, err)
		}
		if !test.ok && err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
}

func TestPrivilegesDataSource(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		if r.URL.Path != "/api/v1/clusters/lab/privileges" {
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
			return
		}
		if got := r.URL.Query().Get("fields"); got != "PrivilegeInfo/*" {
			t.Errorf("unexpected fields %q", got)
		}
		_, _ = w.Write([]byte(`{"items":[` +
			`{"PrivilegeInfo":{"cluster_name":"lab","permission_label":"Cluster User","permission_name":"CLUSTER.USER","principal_name":"alice","principal_type":"USER","privilege_id":7}},` +
			`{"PrivilegeInfo":{"cluster_name":"lab","permission_label":"Cluster Operator","permission_name":"CLUSTER.OPERATOR","principal_name":"ops","principal_type":"GROUP","privilege_id":3}}` +
			`]}`))
	}))

	resource := provider().DataSourcesMap["ambari_privileges"]
	d := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{"cluster_name": "lab"})
	if diagnostics := resource.ReadContext(context.Background(), d, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	privileges := d.Get("privileges").([]interface{})
	if len(privileges) != 2 {
		t.Fatalf("expected two privileges, got %v", privileges)
	}
	first := privileges[0].(map[string]interface{})
	if first["privilege_id"] != "3" || first["principal_name"] != "ops" || first["principal_type"] != "GROUP" {
		t.Fatalf("privileges were not sorted by ID: %v", privileges)
	}
}
