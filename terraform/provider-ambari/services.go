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

type serviceCollection struct {
	Items []struct {
		ServiceInfo struct {
			ServiceName string `json:"service_name"`
			State       string `json:"state"`
		} `json:"ServiceInfo"`
	} `json:"items"`
}

func servicesDataSource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"cluster_name": clusterNameField(false),
			"services": {
				Type:     schema.TypeList,
				Computed: true,
				Elem: &schema.Resource{
					Schema: map[string]*schema.Schema{
						"service_name": {Type: schema.TypeString, Computed: true},
						"state":        {Type: schema.TypeString, Computed: true},
					},
				},
			},
		},
		ReadContext: readServices,
	}
}

func readServices(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	clusterName := d.Get("cluster_name").(string)
	path := "/clusters/" + url.PathEscape(clusterName) + "/services"

	query := url.Values{"fields": {"ServiceInfo/service_name,ServiceInfo/state"}}
	var collection serviceCollection
	if err := c.do(ctx, http.MethodGet, path, query, nil, &collection); err != nil {
		if errors.Is(err, errNotFound) {
			return diag.Errorf("cluster %q not found", clusterName)
		}
		return diag.FromErr(fmt.Errorf("listing services of cluster %q: %w", clusterName, err))
	}

	services := make([]map[string]interface{}, 0, len(collection.Items))
	for _, item := range collection.Items {
		service := item.ServiceInfo
		if service.ServiceName == "" {
			return diag.Errorf("Ambari returned a service without a name for cluster %q", clusterName)
		}
		services = append(services, map[string]interface{}{
			"service_name": service.ServiceName,
			"state":        service.State,
		})
	}
	sort.Slice(services, func(i, j int) bool {
		return services[i]["service_name"].(string) < services[j]["service_name"].(string)
	})

	if err := d.Set("services", services); err != nil {
		return diag.FromErr(err)
	}
	d.SetId(clusterName)
	return nil
}
