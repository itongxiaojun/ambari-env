package main

import (
	"context"
	"encoding/json"
	"net/http"
	"sync/atomic"
	"testing"

	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

func TestBlueprintLifecycle(t *testing.T) {
	handler := requireAuth(t)
	var exists atomic.Bool
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		if r.URL.Path != "/api/v1/blueprints/small" {
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
			return
		}
		switch r.Method {
		case http.MethodPost:
			var payload struct {
				Blueprints struct {
					BlueprintName string `json:"blueprint_name"`
					StackName     string `json:"stack_name"`
					StackVersion  string `json:"stack_version"`
				} `json:"Blueprints"`
				HostGroups []struct {
					Name       string `json:"name"`
					Components []struct {
						Name string `json:"name"`
					} `json:"components"`
					Configurations []map[string]struct {
						Properties map[string]interface{} `json:"properties"`
					} `json:"configurations"`
				} `json:"host_groups"`
				Configurations []map[string]struct {
					Properties map[string]interface{} `json:"properties"`
				} `json:"configurations"`
			}
			if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
				t.Errorf("invalid blueprint payload: %v", err)
				w.WriteHeader(http.StatusBadRequest)
				return
			}
			if payload.Blueprints.BlueprintName != "small" || payload.Blueprints.StackName != "BIGTOP" ||
				payload.Blueprints.StackVersion != "3.3.0" {
				t.Errorf("unexpected blueprint metadata %+v", payload.Blueprints)
			}
			if len(payload.HostGroups) != 1 || payload.HostGroups[0].Name != "worker" ||
				len(payload.HostGroups[0].Components) != 2 {
				t.Errorf("unexpected host groups %+v", payload.HostGroups)
			}
			if len(payload.Configurations) != 1 {
				t.Errorf("unexpected top-level configurations %+v", payload.Configurations)
			}
			exists.Store(true)
			w.WriteHeader(http.StatusCreated)
		case http.MethodGet:
			if !exists.Load() {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			_, _ = w.Write([]byte(`{
				"Blueprints":{"blueprint_name":"small","stack_name":"BIGTOP","stack_version":"3.3.0"},
				"host_groups":[{
					"name":"worker",
					"components":[{"name":"ZOOKEEPER_SERVER"},{"name":"ZOOKEEPER_CLIENT"}],
					"configurations":[{"zoo.cfg":{"properties":{"tickTime":"2000"}}}],
					"cardinality":"NOT SPECIFIED"
				}],
				"configurations":[{"cluster-env":{"properties":{"stack_name":"BIGTOP"}}}],
				"settings":[]
			}`))
		case http.MethodDelete:
			if !exists.Swap(false) {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			w.WriteHeader(http.StatusOK)
		default:
			t.Errorf("unexpected method %s", r.Method)
			w.WriteHeader(http.StatusMethodNotAllowed)
		}
	}))

	p := provider()
	resource := p.ResourcesMap["ambari_blueprint"]
	state := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"blueprint_name": "small",
		"stack_name":     "BIGTOP",
		"stack_version":  "3.3.0",
		"host_groups": []interface{}{map[string]interface{}{
			"name":       "worker",
			"components": []interface{}{"ZOOKEEPER_SERVER", "ZOOKEEPER_CLIENT"},
			"configurations": []interface{}{map[string]interface{}{
				"type":       "zoo.cfg",
				"properties": map[string]interface{}{"tickTime": "2000"},
			}},
		}},
		"configurations": []interface{}{map[string]interface{}{
			"type":       "cluster-env",
			"properties": map[string]interface{}{"stack_name": "BIGTOP"},
		}},
	})
	if diagnostics := resource.CreateContext(context.Background(), state, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if state.Id() != "small" {
		t.Fatalf("unexpected blueprint ID %q", state.Id())
	}
	groups := state.Get("host_groups").(*schema.Set).List()
	group := groups[0].(map[string]interface{})
	components := group["components"].(*schema.Set).List()
	if len(components) != 2 || components[0] != "ZOOKEEPER_CLIENT" || components[1] != "ZOOKEEPER_SERVER" {
		t.Fatalf("components were not normalized: %v", components)
	}

	imported := schema.TestResourceDataRaw(t, resource.Schema, nil)
	imported.SetId("small")
	if diagnostics := resource.ReadContext(context.Background(), imported, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if imported.Get("stack_name") != "BIGTOP" || imported.Get("configurations").(*schema.Set).Len() != 1 {
		t.Fatalf("import refresh did not restore blueprint: %v %v",
			imported.Get("stack_name"), imported.Get("configurations"))
	}

	if diagnostics := resource.DeleteContext(context.Background(), state, meta); diagnostics.HasError() || state.Id() != "" {
		t.Fatalf("delete failed: %v", diagnostics)
	}
	if diagnostics := resource.ReadContext(context.Background(), imported, meta); diagnostics.HasError() || imported.Id() != "" {
		t.Fatalf("refresh after deletion failed: %v", diagnostics)
	}
}

func TestBlueprintRejectsDuplicateHostGroups(t *testing.T) {
	resource := provider().ResourcesMap["ambari_blueprint"]
	state := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"blueprint_name": "small",
		"stack_name":     "BIGTOP",
		"stack_version":  "3.3.0",
		"host_groups": []interface{}{
			map[string]interface{}{"name": "worker", "components": []interface{}{"ZOOKEEPER_SERVER"}},
			map[string]interface{}{"name": "worker", "components": []interface{}{"ZOOKEEPER_CLIENT"}},
		},
	})
	// No client is contacted: duplicate validation happens before the request.
	if diagnostics := resource.CreateContext(context.Background(), state, nil); !diagnostics.HasError() {
		t.Fatal("duplicate host groups should be rejected")
	}
}

func TestBlueprintWithoutConfigurations(t *testing.T) {
	handler := requireAuth(t)
	_, meta := testClient(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler(w, r)
		if r.URL.Path != "/api/v1/blueprints/minimal" {
			t.Errorf("unexpected path %q", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
			return
		}
		switch r.Method {
		case http.MethodPost:
			var payload map[string]interface{}
			if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
				t.Fatal(err)
			}
			if _, present := payload["configurations"]; present {
				t.Error("empty top-level configurations should be omitted")
			}
			groups := payload["host_groups"].([]interface{})
			group := groups[0].(map[string]interface{})
			if _, present := group["configurations"]; present {
				t.Error("empty host group configurations should be omitted")
			}
			w.WriteHeader(http.StatusCreated)
		case http.MethodGet:
			_, _ = w.Write([]byte(`{"Blueprints":{"blueprint_name":"minimal","stack_name":"BIGTOP","stack_version":"3.3.0"},"host_groups":[{"name":"worker","components":[{"name":"ZOOKEEPER_SERVER"}],"configurations":[]}],"configurations":[],"settings":[]}`))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))

	resource := provider().ResourcesMap["ambari_blueprint"]
	state := schema.TestResourceDataRaw(t, resource.Schema, map[string]interface{}{
		"blueprint_name": "minimal",
		"stack_name":     "BIGTOP",
		"stack_version":  "3.3.0",
		"host_groups": []interface{}{map[string]interface{}{
			"name": "worker", "components": []interface{}{"ZOOKEEPER_SERVER"},
		}},
	})
	if diagnostics := resource.CreateContext(context.Background(), state, meta); diagnostics.HasError() {
		t.Fatal(diagnostics)
	}
	if state.Id() != "minimal" {
		t.Fatalf("unexpected ID %q", state.Id())
	}
}
