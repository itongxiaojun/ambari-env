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

type serviceResponse struct {
	ServiceInfo struct {
		ServiceName  string `json:"service_name"`
		State        string `json:"state"`
		DesiredState string `json:"desired_state"`
	} `json:"ServiceInfo"`
}

func servicePath(clusterName, serviceName string) string {
	return "/clusters/" + url.PathEscape(clusterName) + "/services/" + url.PathEscape(serviceName)
}

func serviceResource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"cluster_name": clusterNameField(true),
			"service_name": {Type: schema.TypeString, Required: true, ForceNew: true, ValidateFunc: validation.StringIsNotWhiteSpace},
			"state": {
				Type:     schema.TypeString,
				Optional: true,
				ValidateFunc: func(value interface{}, key string) ([]string, []error) {
					state := value.(string)
					if state != "" && state != "STARTED" && state != "INSTALLED" {
						return nil, []error{fmt.Errorf("%s must be STARTED or INSTALLED", key)}
					}
					return nil, nil
				},
			},
			"current_state": {Type: schema.TypeString, Computed: true},
			"request_id":    {Type: schema.TypeString, Computed: true},
		},
		CreateContext: createService,
		ReadContext:   readServiceResource,
		UpdateContext: updateService,
		DeleteContext: deleteService,
		Importer:      &schema.ResourceImporter{StateContext: schema.ImportStatePassthroughContext},
		Timeouts: &schema.ResourceTimeout{
			Create: schema.DefaultTimeout(30 * time.Minute),
			Update: schema.DefaultTimeout(30 * time.Minute),
			Delete: schema.DefaultTimeout(30 * time.Minute),
		},
	}
}

func parseServiceID(id string) (string, string, error) {
	parts := strings.SplitN(id, "/", 2)
	if len(parts) != 2 || !clusterNamePattern.MatchString(parts[0]) || parts[1] == "" {
		return "", "", fmt.Errorf("service ID %q must use the form <cluster_name>/<service_name>", id)
	}
	return parts[0], parts[1], nil
}

func serviceStateID(clusterName, serviceName string) string {
	return clusterName + "/" + serviceName
}

func createService(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	clusterName := d.Get("cluster_name").(string)
	serviceName := d.Get("service_name").(string)

	var response serviceResponse
	err := c.do(ctx, http.MethodGet, servicePath(clusterName, serviceName), nil, nil, &response)
	if errors.Is(err, errNotFound) {
		return diag.Errorf("service %q does not exist on cluster %q; install it with a Blueprint deployment first",
			serviceName, clusterName)
	}
	if err != nil {
		return diag.FromErr(fmt.Errorf("reading service %q on cluster %q: %w", serviceName, clusterName, err))
	}

	d.SetId(serviceStateID(clusterName, serviceName))
	if desired := d.Get("state").(string); desired != "" && normalizeServiceState(response.ServiceInfo.State) != desired {
		return setServiceState(ctx, d, c, clusterName, serviceName, desired)
	}
	return readService(ctx, d, c, clusterName, serviceName, false)
}

func updateService(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	clusterName := d.Get("cluster_name").(string)
	serviceName := d.Get("service_name").(string)
	return setServiceState(ctx, d, meta.(*client), clusterName, serviceName, d.Get("state").(string))
}

func setServiceState(ctx context.Context, d *schema.ResourceData, c *client, clusterName, serviceName, desired string) diag.Diagnostics {
	payload := map[string]interface{}{"ServiceInfo": map[string]interface{}{"state": desired}}
	var status requestStatusResponse
	resp, err := c.execute(ctx, http.MethodPut, servicePath(clusterName, serviceName), nil, payload, &status)
	if err != nil {
		return diag.FromErr(fmt.Errorf("setting service %q on cluster %q to %s: %w", serviceName, clusterName, desired, err))
	}
	requestID := requestIDFromResponse(resp, status)
	if requestID > 0 {
		if err := d.Set("request_id", strconv.FormatInt(requestID, 10)); err != nil {
			return diag.FromErr(err)
		}
		if _, err := waitForRequest(ctx, c, clusterName, requestID); err != nil {
			return diag.FromErr(err)
		}
	}
	if err := waitForServiceState(ctx, c, clusterName, serviceName, desired); err != nil {
		return diag.FromErr(err)
	}
	return readService(ctx, d, c, clusterName, serviceName, false)
}

func waitForServiceState(ctx context.Context, c *client, clusterName, serviceName, desired string) error {
	for {
		var response serviceResponse
		err := c.do(ctx, http.MethodGet, servicePath(clusterName, serviceName), nil, nil, &response)
		if errors.Is(err, errNotFound) {
			return fmt.Errorf("service %q on cluster %q disappeared while waiting for %s", serviceName, clusterName, desired)
		}
		if err != nil {
			return fmt.Errorf("checking service %q on cluster %q: %w", serviceName, clusterName, err)
		}
		if normalizeServiceState(response.ServiceInfo.State) == desired {
			return nil
		}
		select {
		case <-ctx.Done():
			return fmt.Errorf("timed out waiting for service %q on cluster %q to reach %s (current %s): %w",
				serviceName, clusterName, desired, response.ServiceInfo.State, ctx.Err())
		case <-time.After(5 * time.Second):
		}
	}
}

func requestIDFromResponse(resp *http.Response, status requestStatusResponse) int64 {
	id := status.Requests.ID
	if id <= 0 {
		id = requestIDFromURL(status.Href)
	}
	if id <= 0 && resp != nil {
		id = requestIDFromURL(resp.Header.Get("Location"))
	}
	return id
}

func readServiceResource(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	clusterName, serviceName, err := parseServiceID(d.Id())
	if err != nil {
		return diag.FromErr(err)
	}
	return readService(ctx, d, meta.(*client), clusterName, serviceName, true)
}

func readService(ctx context.Context, d *schema.ResourceData, c *client, clusterName, serviceName string, allowMissing bool) diag.Diagnostics {
	var response serviceResponse
	err := c.do(ctx, http.MethodGet, servicePath(clusterName, serviceName), nil, nil, &response)
	if errors.Is(err, errNotFound) {
		if allowMissing {
			d.SetId("")
			return nil
		}
		return diag.Errorf("service %q disappeared from cluster %q", serviceName, clusterName)
	}
	if err != nil {
		return diag.FromErr(fmt.Errorf("reading service %q on cluster %q: %w", serviceName, clusterName, err))
	}
	service := response.ServiceInfo
	if service.ServiceName == "" {
		return diag.Errorf("Ambari returned incomplete metadata for service %q on cluster %q", serviceName, clusterName)
	}
	for key, value := range map[string]interface{}{
		"cluster_name":  clusterName,
		"service_name":  service.ServiceName,
		"current_state": service.State,
	} {
		if err := d.Set(key, value); err != nil {
			return diag.FromErr(err)
		}
	}
	if d.Get("state").(string) == "" {
		if err := d.Set("state", normalizeServiceState(service.State)); err != nil {
			return diag.FromErr(err)
		}
	}
	d.SetId(serviceStateID(clusterName, serviceName))
	return nil
}

func normalizeServiceState(state string) string {
	switch strings.ToUpper(state) {
	case "STARTED", "STARTING":
		return "STARTED"
	default:
		return "INSTALLED"
	}
}

func deleteService(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	clusterName, serviceName, err := parseServiceID(d.Id())
	if err != nil {
		return diag.FromErr(err)
	}
	c := meta.(*client)
	var status requestStatusResponse
	resp, err := c.execute(ctx, http.MethodDelete, servicePath(clusterName, serviceName), nil, nil, &status)
	if errors.Is(err, errNotFound) {
		d.SetId("")
		return nil
	}
	if err != nil {
		return diag.FromErr(fmt.Errorf("uninstalling service %q from cluster %q: %w", serviceName, clusterName, err))
	}
	requestID := requestIDFromResponse(resp, status)
	if requestID > 0 {
		if err := d.Set("request_id", strconv.FormatInt(requestID, 10)); err != nil {
			return diag.FromErr(err)
		}
		if _, err := waitForRequest(ctx, c, clusterName, requestID); err != nil {
			return diag.FromErr(err)
		}
	}
	// Some Ambari versions do not attach a request to service removal. Wait
	// until the service disappears instead of returning too early.
	for {
		var response serviceResponse
		err := c.do(ctx, http.MethodGet, servicePath(clusterName, serviceName), nil, nil, &response)
		if errors.Is(err, errNotFound) {
			d.SetId("")
			return nil
		}
		if err != nil {
			return diag.FromErr(fmt.Errorf("confirming removal of service %q from cluster %q: %w", serviceName, clusterName, err))
		}
		select {
		case <-ctx.Done():
			return diag.FromErr(fmt.Errorf("waiting for service %q removal from cluster %q: %w", serviceName, clusterName, ctx.Err()))
		case <-time.After(5 * time.Second):
		}
	}
}
