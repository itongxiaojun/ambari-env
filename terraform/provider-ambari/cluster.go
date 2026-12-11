package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"regexp"
	"strconv"

	"github.com/hashicorp/terraform-plugin-sdk/v2/diag"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/validation"
)

var clusterNamePattern = regexp.MustCompile(`^[a-zA-Z0-9_-]{1,100}$`)

func clusterNameField(forceNew bool) *schema.Schema {
	return &schema.Schema{Type: schema.TypeString, Required: true, ForceNew: forceNew,
		ValidateFunc: func(value interface{}, key string) ([]string, []error) {
			if !clusterNamePattern.MatchString(value.(string)) {
				return nil, []error{fmt.Errorf("%s must contain 1 to 100 letters, digits, underscores, or hyphens", key)}
			}
			return nil, nil
		}}
}

func clusterSchema(managed bool) map[string]*schema.Schema {
	return map[string]*schema.Schema{
		"cluster_name":       clusterNameField(managed),
		"cluster_id":         {Type: schema.TypeString, Computed: true},
		"version":            {Type: schema.TypeString, Required: managed, ForceNew: managed, Computed: !managed},
		"provisioning_state": {Type: schema.TypeString, Computed: true},
		"security_type":      {Type: schema.TypeString, Computed: true},
	}
}

func clusterResource() *schema.Resource {
	fields := clusterSchema(true)
	fields["version"].ValidateFunc = validation.StringIsNotWhiteSpace
	return &schema.Resource{
		Schema:        fields,
		CreateContext: createCluster,
		ReadContext: func(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
			return readCluster(ctx, d, meta.(*client), d.Id(), true)
		},
		DeleteContext: deleteCluster,
		Importer:      &schema.ResourceImporter{StateContext: schema.ImportStatePassthroughContext},
	}
}

func clusterDataSource() *schema.Resource {
	return &schema.Resource{
		Schema: clusterSchema(false),
		ReadContext: func(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
			return readCluster(ctx, d, meta.(*client), d.Get("cluster_name").(string), false)
		},
	}
}

func createCluster(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	name := d.Get("cluster_name").(string)
	if !clusterNamePattern.MatchString(name) {
		return diag.Errorf("invalid cluster name %q", name)
	}
	c := meta.(*client)
	body := map[string]map[string]string{"Clusters": {"version": d.Get("version").(string)}}
	if err := c.cluster(ctx, http.MethodPost, name, body, nil); err != nil {
		return diag.FromErr(err)
	}
	d.SetId(name)
	return readCluster(ctx, d, c, name, false)
}

func readCluster(ctx context.Context, d *schema.ResourceData, c *client, name string, allowMissing bool) diag.Diagnostics {
	if !clusterNamePattern.MatchString(name) {
		return diag.Errorf("invalid cluster name %q", name)
	}
	var response clusterResponse
	err := c.cluster(ctx, http.MethodGet, name, nil, &response)
	if errors.Is(err, errClusterMissing) && allowMissing {
		d.SetId("")
		return nil
	}
	if err != nil {
		return diag.Errorf("reading cluster %q: %s", name, err)
	}
	cluster := response.Cluster
	if cluster.Name != name || cluster.ID <= 0 || cluster.Version == "" {
		return diag.Errorf("Ambari returned incomplete or unexpected metadata for cluster %q", name)
	}
	for key, value := range map[string]string{
		"cluster_name":       cluster.Name,
		"cluster_id":         strconv.FormatInt(cluster.ID, 10),
		"version":            cluster.Version,
		"provisioning_state": cluster.ProvisioningState,
		"security_type":      cluster.SecurityType,
	} {
		if err := d.Set(key, value); err != nil {
			return diag.FromErr(err)
		}
	}
	d.SetId(cluster.Name)
	return nil
}

func deleteCluster(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	if !clusterNamePattern.MatchString(d.Id()) {
		return diag.Errorf("invalid cluster name %q", d.Id())
	}
	err := meta.(*client).cluster(ctx, http.MethodDelete, d.Id(), nil, nil)
	if err != nil && !errors.Is(err, errClusterMissing) {
		return diag.FromErr(err)
	}
	d.SetId("")
	return nil
}
