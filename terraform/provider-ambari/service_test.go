package main

import (
	"context"
	"net/http"
	"sync/atomic"
	"testing"
	"time"

	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

func TestServiceStopAndUninstall(t *testing.T) {
	oldInterval := requestPollInterval
	requestPollInterval = time.Millisecond
	defer func() { requestPollInterval = oldInterval }()

	handler := requireAuth(t)
	var stopped atomic.Bool
	var uninstalled atomic.Bool
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		switch {
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab/services/HDFS":
			if uninstalled.Load() {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			state := "STARTED"
			if stopped.Load() {
				state = "INSTALLED"
			}
			_, _ = w.Write([]byte(`{"ServiceInfo":{"service_name":"HDFS","state":"` + state + `"}}`))
		case r.Method == http.MethodPut && r.URL.Path == "/api/v1/clusters/lab/services/HDFS":
			stopped.Store(true)
			w.WriteHeader(http.StatusAccepted)
			_, _ = w.Write([]byte(`{"Requests":{"id":20,"status":"Accepted"}}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab/requests/20":
			_, _ = w.Write([]byte(`{"Requests":{"id":20,"cluster_name":"lab","request_status":"COMPLETED","progress_percent":100}}`))
		case r.Method == http.MethodDelete && r.URL.Path == "/api/v1/clusters/lab/services/HDFS":
			uninstalled.Store(true)
			w.WriteHeader(http.StatusAccepted)
			_, _ = w.Write([]byte(`{"Requests":{"id":21,"status":"Accepted"}}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/v1/clusters/lab/requests/21":
			_, _ = w.Write([]byte(`{"Requests":{"id":21,"cluster_name":"lab","request_status":"COMPLETED","progress_percent":100}}`))
		default:
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	resource := provider().ResourcesMap["ambari_service"]
	state := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"cluster_name": "lab", "service_name": "HDFS", "state": "INSTALLED",
	})
	if diagnostics := resource.CreateContext(context.Background(), state, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if state.Id() != "lab/HDFS" || state.Get("request_id") != "20" || state.Get("current_state") != "INSTALLED" {
		t.Fatalf("unexpected service state: ID=%q request=%v current=%v",
			state.Id(), state.Get("request_id"), state.Get("current_state"))
	}

	if diagnostics := resource.DeleteContext(context.Background(), state, meta); diagnostics.HasError() || state.Id() != "" {
		t.Fatalf("uninstall failed: %v", diagnostics)
	}
}

func TestServiceImportUsesCurrentState(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		if r.URL.Path != "/api/v1/clusters/lab/services/TEZ" {
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
			return
		}
		_, _ = w.Write([]byte(`{"ServiceInfo":{"service_name":"TEZ","state":"INSTALLED"}}`))
	}))

	resource := provider().ResourcesMap["ambari_service"]
	imported := schema.TestResourceDataRaw(t, resource.Schema, nil)
	imported.SetId("lab/TEZ")
	if diagnostics := resource.ReadContext(context.Background(), imported, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if imported.Get("state") != "INSTALLED" || imported.Get("current_state") != "INSTALLED" {
		t.Fatalf("import should adopt current state: state=%v current=%v",
			imported.Get("state"), imported.Get("current_state"))
	}
}

func TestParseServiceID(t *testing.T) {
	if cluster, service, err := parseServiceID("lab/HDFS"); err != nil || cluster != "lab" || service != "HDFS" {
		t.Fatalf("unexpected parse result: %q %q %v", cluster, service, err)
	}
	for _, id := range []string{"lab", "/HDFS", "lab/"} {
		if _, _, err := parseServiceID(id); err == nil {
			t.Fatalf("expected %q to be rejected", id)
		}
	}
}
