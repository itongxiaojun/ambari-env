package main

import (
	"context"
	"net/http"
	"testing"

	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

func TestAmbariRequestDataSource(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		if r.URL.Path != "/api/v1/clusters/lab/requests/3" {
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
			return
		}
		if got := r.URL.Query().Get("fields"); got != "Requests/*" {
			t.Errorf("unexpected fields %q", got)
		}
		_, _ = w.Write([]byte(`{"Requests":{"cluster_name":"lab","id":3,"request_status":"COMPLETED","progress_percent":100,` +
			`"request_context":"Install Services","create_time":1796655416523,"start_time":1796655416523,` +
			`"end_time":1796655650194,"failed_task_count":0,"aborted_task_count":0,"completed_task_count":17,"task_count":17}}`))
	}))

	resource := provider().DataSourcesMap["ambari_request"]
	d := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"cluster_name": "lab", "request_id": "3",
	})
	if diagnostics := resource.ReadContext(context.Background(), d, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if d.Get("status") != "COMPLETED" || d.Get("progress_percent") != 100.0 || d.Get("terminal") != true {
		t.Fatalf("unexpected request state: status=%v progress=%v terminal=%v",
			d.Get("status"), d.Get("progress_percent"), d.Get("terminal"))
	}
	if d.Get("task_count") != 17 || d.Get("completed_task_count") != 17 {
		t.Fatalf("unexpected task counts: %v %v", d.Get("task_count"), d.Get("completed_task_count"))
	}
	if d.Get("create_time") == "" || d.Get("end_time") == "" {
		t.Fatalf("request times were not formatted: %v %v", d.Get("create_time"), d.Get("end_time"))
	}
}

func TestAmbariRequestsDataSource(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		if r.URL.Path != "/api/v1/clusters/lab/requests" {
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
			return
		}
		query := r.URL.Query()
		if got := query.Get("Requests/request_status"); got != "FAILED" {
			t.Errorf("status predicate was not sent: %q", got)
		}
		if got := query.Get("page_size"); got != "5" {
			t.Errorf("unexpected page_size %q", got)
		}
		_, _ = w.Write([]byte(`{"items":[` +
			`{"Requests":{"id":2,"request_status":"FAILED","progress_percent":60,"request_context":"Install","create_time":1796655416523,"end_time":1796655650194}},` +
			`{"Requests":{"id":5,"request_status":"FAILED","progress_percent":30,"request_context":"Start","create_time":1796655516523,"end_time":1796655610194}}` +
			`]}`))
	}))

	resource := provider().DataSourcesMap["ambari_requests"]
	d := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"cluster_name": "lab", "status": "FAILED", "limit": 5,
	})
	if diagnostics := resource.ReadContext(context.Background(), d, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	requests := d.Get("requests").([]interface{})
	if len(requests) != 2 {
		t.Fatalf("expected two requests, got %v", requests)
	}
	first := requests[0].(map[string]interface{})
	if first["request_id"] != "5" || first["status"] != "FAILED" || first["progress_percent"] != 30.0 {
		t.Fatalf("requests were not sorted newest first: %v", requests)
	}
}
