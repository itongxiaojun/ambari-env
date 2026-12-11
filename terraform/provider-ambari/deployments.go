package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/hashicorp/terraform-plugin-sdk/v2/diag"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/validation"
)

// requestPollInterval is a variable so tests can avoid real-time waits.
var requestPollInterval = 5 * time.Second

type deploymentClusterResponse struct {
	Cluster struct {
		Name              string `json:"cluster_name"`
		ID                int64  `json:"cluster_id"`
		Version           string `json:"version"`
		ProvisioningState string `json:"provisioning_state"`
		SecurityType      string `json:"security_type"`
	} `json:"Clusters"`
}

type requestStatusResponse struct {
	Href     string `json:"href"`
	Requests struct {
		ID      int64  `json:"id"`
		Status  string `json:"status"`
		Message string `json:"message"`
	} `json:"Requests"`
}

func clusterDeploymentResource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"cluster_name": clusterNameField(true),
			"blueprint_name": {
				Type:         schema.TypeString,
				Required:     true,
				ForceNew:     true,
				ValidateFunc: validation.StringIsNotWhiteSpace,
			},
			"repository_version": {
				Type:         schema.TypeString,
				Optional:     true,
				ForceNew:     true,
				ValidateFunc: validation.StringIsNotWhiteSpace,
			},
			"default_password": {
				Type:      schema.TypeString,
				Optional:  true,
				ForceNew:  true,
				Sensitive: true,
			},
			"config_recommendation_strategy": {
				Type:     schema.TypeString,
				Optional: true,
				ForceNew: true,
				ValidateFunc: validation.StringInSlice([]string{
					"NEVER_APPLY", "ALWAYS_APPLY", "ALWAYS_APPLY_DONT_OVERRIDE_CUSTOM_VALUES",
				}, false),
			},
			"host_groups": {
				Type:     schema.TypeList,
				Required: true,
				ForceNew: true,
				MinItems: 1,
				Elem: &schema.Resource{
					Schema: map[string]*schema.Schema{
						"name": {Type: schema.TypeString, Required: true, ValidateFunc: validation.StringIsNotWhiteSpace},
						"hosts": {
							Type:     schema.TypeList,
							Required: true,
							MinItems: 1,
							Elem:     &schema.Schema{Type: schema.TypeString},
						},
						"configurations": configurationSchema(false, false),
					},
				},
			},
			"configurations":     configurationSchema(false, true),
			"cluster_id":         {Type: schema.TypeString, Computed: true},
			"request_id":         {Type: schema.TypeString, Computed: true},
			"provisioning_state": {Type: schema.TypeString, Computed: true},
			"security_type":      {Type: schema.TypeString, Computed: true},
			"version":            {Type: schema.TypeString, Computed: true},
		},
		CreateContext: createClusterDeployment,
		ReadContext:   readClusterDeploymentResource,
		DeleteContext: deleteClusterDeployment,
		Timeouts: &schema.ResourceTimeout{
			Create: schema.DefaultTimeout(60 * time.Minute),
			Delete: schema.DefaultTimeout(15 * time.Minute),
		},
	}
}

func expandDeploymentHostGroups(raw []interface{}) ([]map[string]interface{}, error) {
	hostGroups := make([]map[string]interface{}, 0, len(raw))
	names := make(map[string]bool)
	hosts := make(map[string]bool)
	for _, item := range raw {
		group := item.(map[string]interface{})
		name := group["name"].(string)
		if names[name] {
			return nil, fmt.Errorf("host group %q is declared more than once", name)
		}
		names[name] = true

		groupHosts := make([]map[string]string, 0)
		for _, host := range group["hosts"].([]interface{}) {
			fqdn := host.(string)
			if hosts[fqdn] {
				return nil, fmt.Errorf("host %q is assigned to more than one host group", fqdn)
			}
			hosts[fqdn] = true
			groupHosts = append(groupHosts, map[string]string{"fqdn": fqdn})
		}
		hostGroup := map[string]interface{}{"name": name, "hosts": groupHosts}
		if configurations := expandConfigurations(group["configurations"]); len(configurations) > 0 {
			hostGroup["configurations"] = configurations
		}
		hostGroups = append(hostGroups, hostGroup)
	}
	return hostGroups, nil
}

func createClusterDeployment(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	clusterName := d.Get("cluster_name").(string)
	hostGroups, err := expandDeploymentHostGroups(d.Get("host_groups").([]interface{}))
	if err != nil {
		return diag.FromErr(err)
	}
	payload := map[string]interface{}{
		"blueprint":   d.Get("blueprint_name").(string),
		"host_groups": hostGroups,
	}
	if repositoryVersion := d.Get("repository_version").(string); repositoryVersion != "" {
		payload["repository_version"] = repositoryVersion
	}
	if password := d.Get("default_password").(string); password != "" {
		payload["default_password"] = password
	}
	if strategy := d.Get("config_recommendation_strategy").(string); strategy != "" {
		payload["config_recommendation_strategy"] = strategy
	}
	if configurations := expandConfigurations(d.Get("configurations")); len(configurations) > 0 {
		payload["configurations"] = configurations
	}

	var status requestStatusResponse
	resp, err := c.execute(ctx, http.MethodPost, "/clusters/"+url.PathEscape(clusterName), nil, payload, &status)
	if err != nil {
		return diag.FromErr(fmt.Errorf("submitting blueprint deployment for cluster %q: %w", clusterName, err))
	}

	requestID := status.Requests.ID
	if requestID <= 0 {
		requestID = requestIDFromURL(status.Href)
	}
	if requestID <= 0 && resp != nil {
		requestID = requestIDFromURL(resp.Header.Get("Location"))
	}
	if requestID <= 0 {
		found, findErr := findDeploymentRequest(ctx, c, clusterName)
		if findErr == nil {
			requestID = found
		}
	}
	if requestID <= 0 {
		return diag.Errorf("Ambari accepted the deployment of cluster %q but did not return a request ID; "+
			"inspect the cluster and its requests before retrying", clusterName)
	}

	if err := d.Set("request_id", strconv.FormatInt(requestID, 10)); err != nil {
		return diag.FromErr(err)
	}
	if _, err := waitForRequest(ctx, c, clusterName, requestID); err != nil {
		return diag.FromErr(err)
	}

	for attempt := 0; attempt < 30; attempt++ {
		diagnostics := readDeployment(ctx, d, c, clusterName, true)
		if diagnostics.HasError() {
			return diagnostics
		}
		if d.Id() != "" {
			return nil
		}
		select {
		case <-ctx.Done():
			return diag.FromErr(fmt.Errorf("deployment request %d completed but cluster %q is not readable: %w",
				requestID, clusterName, ctx.Err()))
		case <-time.After(2 * time.Second):
		}
	}
	return diag.Errorf("deployment request %d completed but cluster %q is still not readable", requestID, clusterName)
}

// findDeploymentRequest locates the provisioning request when Ambari does not
// include its ID in the create response.
func findDeploymentRequest(ctx context.Context, c *client, clusterName string) (int64, error) {
	query := url.Values{
		"fields":    {"Requests/id,Requests/request_context,Requests/create_time"},
		"page_size": {"30"},
	}
	needle := fmt.Sprintf("Provision Cluster '%s'", clusterName)
	for attempt := 0; attempt < 5; attempt++ {
		if attempt > 0 {
			select {
			case <-ctx.Done():
				return 0, ctx.Err()
			case <-time.After(500 * time.Millisecond):
			}
		}
		var collection requestListResponse
		if err := c.do(ctx, http.MethodGet, requestsPath(clusterName), query, nil, &collection); err != nil {
			if errors.Is(err, errNotFound) {
				continue
			}
			return 0, err
		}
		var found int64
		for _, item := range collection.Items {
			if strings.Contains(item.Requests.RequestContext, needle) && item.Requests.ID > found {
				found = item.Requests.ID
			}
		}
		if found > 0 {
			return found, nil
		}
	}
	return 0, fmt.Errorf("no provisioning request found for cluster %q", clusterName)
}

func requestIDFromURL(raw string) int64 {
	if raw == "" {
		return 0
	}
	parsed, err := url.Parse(raw)
	if err != nil {
		return 0
	}
	parts := strings.Split(strings.Trim(parsed.Path, "/"), "/")
	id, err := strconv.ParseInt(parts[len(parts)-1], 10, 64)
	if err != nil || id <= 0 {
		return 0
	}
	return id
}

func waitForRequest(ctx context.Context, c *client, clusterName string, requestID int64) (requestInfo, error) {
	query := url.Values{"fields": {"Requests/*"}}
	var last requestInfo
	for {
		var response requestResponse
		if err := c.do(ctx, http.MethodGet, requestPath(clusterName, requestID), query, nil, &response); err != nil {
			if ctxErr := ctx.Err(); ctxErr != nil {
				return last, deploymentWaitError(ctxErr, clusterName, requestID, last)
			}
			if errors.Is(err, errNotFound) {
				return last, fmt.Errorf("deployment request %d not found on cluster %q", requestID, clusterName)
			}
			return last, fmt.Errorf("polling deployment request %d on cluster %q: %w", requestID, clusterName, err)
		}
		last = response.Requests
		switch strings.ToUpper(last.RequestStatus) {
		case "COMPLETED":
			return last, nil
		case "FAILED", "ABORTED", "TIMEDOUT":
			return last, fmt.Errorf("cluster deployment request %d ended with status %s (progress %.0f%%, failed tasks %d, "+
				"aborted tasks %d); inspect /api/v1/clusters/%s/requests/%d or the ambari_request data source",
				requestID, last.RequestStatus, last.ProgressPercent, last.FailedTaskCount, last.AbortedTaskCount,
				clusterName, requestID)
		}
		select {
		case <-ctx.Done():
			return last, deploymentWaitError(ctx.Err(), clusterName, requestID, last)
		case <-time.After(requestPollInterval):
		}
	}
}

func deploymentWaitError(cause error, clusterName string, requestID int64, last requestInfo) error {
	if errors.Is(cause, context.DeadlineExceeded) {
		return fmt.Errorf("timed out waiting for cluster deployment request %d (last status %s, progress %.0f%%); "+
			"the deployment may still be running: inspect /api/v1/clusters/%s/requests/%d or raise timeouts.create",
			requestID, last.RequestStatus, last.ProgressPercent, clusterName, requestID)
	}
	return fmt.Errorf("wait for cluster deployment request %d canceled: %w", requestID, cause)
}

func readClusterDeploymentResource(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	return readDeployment(ctx, d, meta.(*client), d.Id(), true)
}

func readDeployment(ctx context.Context, d *schema.ResourceData, c *client, clusterName string, allowMissing bool) diag.Diagnostics {
	if !clusterNamePattern.MatchString(clusterName) {
		return diag.Errorf("invalid cluster name %q", clusterName)
	}
	query := url.Values{"fields": {"Clusters/cluster_name,Clusters/cluster_id,Clusters/version,Clusters/provisioning_state,Clusters/security_type"}}
	var response deploymentClusterResponse
	err := c.do(ctx, http.MethodGet, "/clusters/"+url.PathEscape(clusterName), query, nil, &response)
	if errors.Is(err, errNotFound) {
		if allowMissing {
			d.SetId("")
			return nil
		}
		return diag.Errorf("cluster %q not found", clusterName)
	}
	if err != nil {
		return diag.FromErr(fmt.Errorf("reading cluster %q: %w", clusterName, err))
	}
	cluster := response.Cluster
	if cluster.Name != clusterName || cluster.ID <= 0 || cluster.Version == "" {
		return diag.Errorf("Ambari returned incomplete or unexpected metadata for cluster %q", clusterName)
	}
	for key, value := range map[string]interface{}{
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

func deleteClusterDeployment(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	clusterName := d.Id()
	if !clusterNamePattern.MatchString(clusterName) {
		return diag.Errorf("invalid cluster name %q", clusterName)
	}
	err := meta.(*client).do(ctx, http.MethodDelete, "/clusters/"+url.PathEscape(clusterName), nil, nil, nil)
	if err != nil && !errors.Is(err, errNotFound) {
		return diag.FromErr(fmt.Errorf("deleting cluster %q: %w", clusterName, err))
	}
	d.SetId("")
	return nil
}
