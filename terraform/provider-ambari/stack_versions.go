package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"sort"
	"strconv"

	"github.com/hashicorp/terraform-plugin-sdk/v2/diag"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

type clusterStackVersionCollection struct {
	Items []struct {
		ClusterStackVersions struct {
			ID                int64               `json:"id"`
			RepositoryVersion int64               `json:"repository_version"`
			Stack             string              `json:"stack"`
			Version           string              `json:"version"`
			State             string              `json:"state"`
			SupportsRevert    bool                `json:"supports_revert"`
			HostStates        map[string][]string `json:"host_states"`
		} `json:"ClusterStackVersions"`
	} `json:"items"`
}

func stackVersionsDataSource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"cluster_name": clusterNameField(false),
			"stack_versions": {
				Type:     schema.TypeList,
				Computed: true,
				Elem: &schema.Resource{
					Schema: map[string]*schema.Schema{
						"id":                 {Type: schema.TypeString, Computed: true},
						"repository_version": {Type: schema.TypeString, Computed: true},
						"stack":              {Type: schema.TypeString, Computed: true},
						"version":            {Type: schema.TypeString, Computed: true},
						"state":              {Type: schema.TypeString, Computed: true},
						"supports_revert":    {Type: schema.TypeBool, Computed: true},
						"host_states": {
							Type:     schema.TypeList,
							Computed: true,
							Elem: &schema.Resource{
								Schema: map[string]*schema.Schema{
									"state": {Type: schema.TypeString, Computed: true},
									"hosts": {
										Type:     schema.TypeList,
										Computed: true,
										Elem:     &schema.Schema{Type: schema.TypeString},
									},
								},
							},
						},
					},
				},
			},
		},
		ReadContext: readStackVersions,
	}
}

func readStackVersions(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	clusterName := d.Get("cluster_name").(string)
	path := "/clusters/" + url.PathEscape(clusterName) + "/stack_versions"

	query := url.Values{"fields": {"ClusterStackVersions/cluster_name,ClusterStackVersions/id,ClusterStackVersions/repository_version,ClusterStackVersions/stack,ClusterStackVersions/version,ClusterStackVersions/state,ClusterStackVersions/supports_revert,ClusterStackVersions/host_states"}}
	var collection clusterStackVersionCollection
	if err := c.do(ctx, http.MethodGet, path, query, nil, &collection); err != nil {
		if errors.Is(err, errNotFound) {
			return diag.Errorf("cluster %q not found", clusterName)
		}
		return diag.FromErr(fmt.Errorf("listing stack versions of cluster %q: %w", clusterName, err))
	}

	versions := make([]map[string]interface{}, 0, len(collection.Items))
	for _, item := range collection.Items {
		version := item.ClusterStackVersions
		if version.ID <= 0 {
			return diag.Errorf("Ambari returned a stack version without an ID for cluster %q", clusterName)
		}
		hostStates := make([]map[string]interface{}, 0, len(version.HostStates))
		for _, state := range sortedKeys(version.HostStates) {
			hostStates = append(hostStates, map[string]interface{}{
				"state": state,
				"hosts": version.HostStates[state],
			})
		}
		versions = append(versions, map[string]interface{}{
			"id":                 strconv.FormatInt(version.ID, 10),
			"repository_version": strconv.FormatInt(version.RepositoryVersion, 10),
			"stack":              version.Stack,
			"version":            version.Version,
			"state":              version.State,
			"supports_revert":    version.SupportsRevert,
			"host_states":        hostStates,
		})
	}
	sort.Slice(versions, func(i, j int) bool {
		left, _ := strconv.ParseInt(versions[i]["id"].(string), 10, 64)
		right, _ := strconv.ParseInt(versions[j]["id"].(string), 10, 64)
		return left < right
	})

	if err := d.Set("stack_versions", versions); err != nil {
		return diag.FromErr(err)
	}
	d.SetId(clusterName)
	return nil
}

func sortedKeys(values map[string][]string) []string {
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	return keys
}
