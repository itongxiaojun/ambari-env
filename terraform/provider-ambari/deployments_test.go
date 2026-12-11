package main

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

func deploymentState(t *testing.T, clusterName string) *schema.ResourceData {
	t.Helper()
	resource := provider().ResourcesMap["ambari_cluster_deployment"]
	return schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"cluster_name":       clusterName,
		"blueprint_name":     "small",
		"repository_version": "1",
		"host_groups": []interface{}{map[string]interface{}{
			"name":  "worker",
			"hosts": []interface{}{"worker1.bigtop.apache.org"},
		}},
		"configurations": []interface{}{map[string]interface{}{
			"type":       "cluster-env",
			"properties": map[string]interface{}{"stack_name": "BIGTOP"},
		}},
	})
}

func TestClusterDeploymentLifecycle(t *testing.T) {
	oldInterval := requestPollInterval
	requestPollInterval = time.Millisecond
	defer func() { requestPollInterval = oldInterval }()

	handler := requireAuth(t)
	var polls atomic.Int32
	var deleted atomic.Bool
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/api/v1/clusters/lab2":
			var payload struct {
				Blueprint         string `json:"blueprint"`
				RepositoryVersion string `json:"repository_version"`
				HostGroups        []struct {
					Name  string `json:"name"`
					Hosts []struct {
						FQDN string `json:"fqdn"`
					} `json:"hosts"`
				} `json:"host_groups"`
				Configurations []map[string]struct {
					Properties map[string]interface{} `json:"properties"`
				} `json:"configurations"`
			}
			if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
				t.Errorf("invalid deployment payload: %v", err)
				w.WriteHeader(http.StatusBadRequest)
				return
			}
			if payload.Blueprint != "small" || payload.RepositoryVersion != "1" ||
				len(payload.HostGroups) != 1 || payload.HostGroups[0].Hosts[0].FQDN != "worker1.bigtop.apache.org" ||
				len(payload.Configurations) != 1 {
				t.Errorf("unexpected deployment payload %+v", payload)
			}
			w.WriteHeader(http.StatusAccepted)
			_, _ = w.Write([]byte(`{"href":"http://ambari/api/v1/clusters/lab2/requests/9","Requests":{"id":9,"status":"Accepted"}}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab2/requests/9":
			if polls.Add(1) == 1 {
				_, _ = w.Write([]byte(`{"Requests":{"id":9,"cluster_name":"lab2","request_status":"IN_PROGRESS","progress_percent":40}}`))
				return
			}
			_, _ = w.Write([]byte(`{"Requests":{"id":9,"cluster_name":"lab2","request_status":"COMPLETED","progress_percent":100,"failed_task_count":0}}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab2":
			if deleted.Load() {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			_, _ = w.Write([]byte(`{"Clusters":{"cluster_name":"lab2","cluster_id":60,"version":"BIGTOP-3.3.0","provisioning_state":"INSTALLED","security_type":"NONE"}}`))
		case r.Method == http.MethodDelete && r.URL.Path == "/api/v1/clusters/lab2":
			deleted.Store(true)
			w.WriteHeader(http.StatusNoContent)
		default:
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	resource := provider().ResourcesMap["ambari_cluster_deployment"]
	state := deploymentState(t, "lab2")
	if diagnostics := resource.CreateContext(context.Background(), state, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if state.Id() != "lab2" || state.Get("request_id") != "9" || state.Get("cluster_id") != "60" ||
		state.Get("provisioning_state") != "INSTALLED" {
		t.Fatalf("unexpected deployment state: ID=%q request=%v cluster_id=%v state=%v",
			state.Id(), state.Get("request_id"), state.Get("cluster_id"), state.Get("provisioning_state"))
	}
	if polls.Load() < 2 {
		t.Fatalf("expected at least two request polls, got %d", polls.Load())
	}

	imported := schema.TestResourceDataRaw(t, resource.Schema, nil)
	imported.SetId("lab2")
	if diagnostics := resource.ReadContext(context.Background(), imported, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if imported.Get("version") != "BIGTOP-3.3.0" {
		t.Fatalf("import refresh did not restore cluster version: %v", imported.Get("version"))
	}

	if diagnostics := resource.DeleteContext(context.Background(), state, meta); diagnostics.HasError() || state.Id() != "" {
		t.Fatalf("delete failed: %v", diagnostics)
	}
	if diagnostics := resource.ReadContext(context.Background(), imported, meta); diagnostics.HasError() || imported.Id() != "" {
		t.Fatalf("refresh after deletion failed: %v", diagnostics)
	}
}

func TestClusterDeploymentRequestFailure(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/api/v1/clusters/lab3":
			w.WriteHeader(http.StatusAccepted)
			_, _ = w.Write([]byte(`{"Requests":{"id":12,"status":"Accepted"}}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab3/requests/12":
			_, _ = w.Write([]byte(`{"Requests":{"id":12,"cluster_name":"lab3","request_status":"FAILED","progress_percent":35,"failed_task_count":2}}`))
		default:
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	resource := provider().ResourcesMap["ambari_cluster_deployment"]
	state := deploymentState(t, "lab3")
	diagnostics := resource.CreateContext(context.Background(), state, meta)
	if !diagnostics.HasError() {
		t.Fatal("a failed provisioning request must fail the create")
	}
	if !strings.Contains(diagnostics[0].Summary, "request 12 ended with status FAILED") {
		t.Fatalf("diagnostic should identify the failed request: %v", diagnostics)
	}
}

func TestClusterDeploymentTimeout(t *testing.T) {
	oldInterval := requestPollInterval
	requestPollInterval = 5 * time.Millisecond
	defer func() { requestPollInterval = oldInterval }()

	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/api/v1/clusters/lab4":
			w.WriteHeader(http.StatusAccepted)
			_, _ = w.Write([]byte(`{"Requests":{"id":13,"status":"Accepted"}}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab4/requests/13":
			_, _ = w.Write([]byte(`{"Requests":{"id":13,"cluster_name":"lab4","request_status":"IN_PROGRESS","progress_percent":10}}`))
		default:
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	resource := provider().ResourcesMap["ambari_cluster_deployment"]
	state := deploymentState(t, "lab4")
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Millisecond)
	defer cancel()
	diagnostics := resource.CreateContext(ctx, state, meta)
	if !diagnostics.HasError() {
		t.Fatal("a timed out wait must fail the create")
	}
	if !strings.Contains(diagnostics[0].Summary, "timed out waiting for cluster deployment request 13") {
		t.Fatalf("diagnostic should report the timeout and request ID: %v", diagnostics)
	}
}

func TestClusterDeploymentRequestIDFallback(t *testing.T) {
	oldInterval := requestPollInterval
	requestPollInterval = time.Millisecond
	defer func() { requestPollInterval = oldInterval }()

	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/api/v1/clusters/lab5":
			w.WriteHeader(http.StatusAccepted)
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab5/requests":
			_, _ = w.Write([]byte(`{"items":[{"Requests":{"id":14,"request_context":"Logical Request: Provision Cluster 'lab5'"}}]}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab5/requests/14":
			_, _ = w.Write([]byte(`{"Requests":{"id":14,"cluster_name":"lab5","request_status":"COMPLETED","progress_percent":100}}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab5":
			_, _ = w.Write([]byte(`{"Clusters":{"cluster_name":"lab5","cluster_id":61,"version":"BIGTOP-3.3.0","provisioning_state":"INSTALLED","security_type":"NONE"}}`))
		default:
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	resource := provider().ResourcesMap["ambari_cluster_deployment"]
	state := deploymentState(t, "lab5")
	if diagnostics := resource.CreateContext(context.Background(), state, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if state.Get("request_id") != "14" || state.Id() != "lab5" {
		t.Fatalf("fallback request lookup failed: request_id=%v id=%q", state.Get("request_id"), state.Id())
	}
}
