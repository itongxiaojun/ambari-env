package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"sort"

	"github.com/hashicorp/terraform-plugin-sdk/v2/diag"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

type hostCollection struct {
	Items []struct {
		Hosts struct {
			HostName         string `json:"host_name"`
			IP               string `json:"ip"`
			RackInfo         string `json:"rack_info"`
			HostState        string `json:"host_state"`
			HostStatus       string `json:"host_status"`
			MaintenanceState string `json:"maintenance_state"`
		} `json:"Hosts"`
	} `json:"items"`
}

func hostsDataSource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"cluster_name": clusterNameField(false),
			"hosts": {
				Type:     schema.TypeList,
				Computed: true,
				Elem: &schema.Resource{
					Schema: map[string]*schema.Schema{
						"host_name":         {Type: schema.TypeString, Computed: true},
						"ip":                {Type: schema.TypeString, Computed: true},
						"rack_info":         {Type: schema.TypeString, Computed: true},
						"host_state":        {Type: schema.TypeString, Computed: true},
						"host_status":       {Type: schema.TypeString, Computed: true},
						"maintenance_state": {Type: schema.TypeString, Computed: true},
					},
				},
			},
		},
		ReadContext: readHosts,
	}
}

func readHosts(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	clusterName := d.Get("cluster_name").(string)
	path := "/clusters/" + url.PathEscape(clusterName) + "/hosts"

	query := url.Values{"fields": {"Hosts/host_name,Hosts/ip,Hosts/rack_info,Hosts/host_state,Hosts/host_status,Hosts/maintenance_state"}}
	var collection hostCollection
	if err := c.do(ctx, http.MethodGet, path, query, nil, &collection); err != nil {
		if errors.Is(err, errNotFound) {
			return diag.Errorf("cluster %q not found", clusterName)
		}
		return diag.FromErr(fmt.Errorf("listing hosts of cluster %q: %w", clusterName, err))
	}

	hosts := make([]map[string]interface{}, 0, len(collection.Items))
	for _, item := range collection.Items {
		host := item.Hosts
		if host.HostName == "" {
			return diag.Errorf("Ambari returned a host without a name for cluster %q", clusterName)
		}
		hosts = append(hosts, map[string]interface{}{
			"host_name":         host.HostName,
			"ip":                host.IP,
			"rack_info":         host.RackInfo,
			"host_state":        host.HostState,
			"host_status":       host.HostStatus,
			"maintenance_state": host.MaintenanceState,
		})
	}
	sort.Slice(hosts, func(i, j int) bool { return hosts[i]["host_name"].(string) < hosts[j]["host_name"].(string) })

	if err := d.Set("hosts", hosts); err != nil {
		return diag.FromErr(err)
	}
	d.SetId(clusterName)
	return nil
}
