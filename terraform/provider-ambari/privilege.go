package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/hashicorp/terraform-plugin-sdk/v2/diag"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/validation"
)

var clusterPermissionNames = []string{
	"CLUSTER.USER",
	"CLUSTER.ADMINISTRATOR",
	"CLUSTER.OPERATOR",
	"SERVICE.ADMINISTRATOR",
	"SERVICE.OPERATOR",
}

type privilegeInfo struct {
	ClusterName     string `json:"cluster_name"`
	PermissionLabel string `json:"permission_label"`
	PermissionName  string `json:"permission_name"`
	PrincipalName   string `json:"principal_name"`
	PrincipalType   string `json:"principal_type"`
	PrivilegeID     int64  `json:"privilege_id"`
}

type privilegeResponse struct {
	PrivilegeInfo privilegeInfo `json:"PrivilegeInfo"`
}

type privilegeCollection struct {
	Items []struct {
		PrivilegeInfo privilegeInfo `json:"PrivilegeInfo"`
	} `json:"items"`
}

func privilegeResource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"cluster_name":     clusterNameField(true),
			"principal_name":   {Type: schema.TypeString, Required: true, ForceNew: true, ValidateFunc: validation.StringIsNotWhiteSpace},
			"principal_type":   {Type: schema.TypeString, Required: true, ForceNew: true, ValidateFunc: validation.StringInSlice([]string{"USER", "GROUP"}, false)},
			"permission_name":  {Type: schema.TypeString, Required: true, ForceNew: true, ValidateFunc: validation.StringInSlice(clusterPermissionNames, false)},
			"privilege_id":     {Type: schema.TypeString, Computed: true},
			"permission_label": {Type: schema.TypeString, Computed: true},
		},
		CreateContext: createPrivilege,
		ReadContext:   readPrivilegeResource,
		DeleteContext: deletePrivilege,
		Importer:      &schema.ResourceImporter{StateContext: schema.ImportStatePassthroughContext},
	}
}

func privilegePath(clusterName string) string {
	return "/clusters/" + url.PathEscape(clusterName) + "/privileges"
}

func privilegeStateID(clusterName string, privilegeID int64) string {
	return fmt.Sprintf("%s/%d", clusterName, privilegeID)
}

func parsePrivilegeID(id string) (string, int64, error) {
	parts := strings.SplitN(id, "/", 2)
	if len(parts) != 2 || !clusterNamePattern.MatchString(parts[0]) {
		return "", 0, fmt.Errorf("privilege ID %q must use the form <cluster_name>/<privilege_id>", id)
	}
	privilegeID, err := strconv.ParseInt(parts[1], 10, 64)
	if err != nil || privilegeID <= 0 {
		return "", 0, fmt.Errorf("privilege ID %q must use the form <cluster_name>/<privilege_id>", id)
	}
	return parts[0], privilegeID, nil
}

func createPrivilege(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	clusterName := d.Get("cluster_name").(string)
	permissionName := d.Get("permission_name").(string)
	principalName := d.Get("principal_name").(string)
	principalType := d.Get("principal_type").(string)

	payload := map[string]interface{}{"PrivilegeInfo": map[string]interface{}{
		"permission_name": permissionName,
		"principal_name":  principalName,
		"principal_type":  principalType,
	}}
	var response privilegeResponse
	path := privilegePath(clusterName)
	if err := c.do(ctx, http.MethodPost, path, nil, payload, &response); err != nil {
		return diag.FromErr(fmt.Errorf("creating %s privilege %s/%s on cluster %q: %w",
			permissionName, principalType, principalName, clusterName, err))
	}

	privilegeID := response.PrivilegeInfo.PrivilegeID
	if privilegeID <= 0 {
		found, err := findPrivilegeID(ctx, c, clusterName, permissionName, principalName, principalType)
		if err != nil {
			return diag.FromErr(err)
		}
		privilegeID = found
	}
	d.SetId(privilegeStateID(clusterName, privilegeID))
	return readPrivilege(ctx, d, c, clusterName, privilegeID, false)
}

// findPrivilegeID locates a privilege by its binding when the create response
// does not include the new ID. Ambari answers a successful create with an empty
// body and no Location header, so the binding is looked up by listing.
func findPrivilegeID(ctx context.Context, c *client, clusterName, permissionName, principalName, principalType string) (int64, error) {
	query := url.Values{"fields": {"PrivilegeInfo/*"}}
	for attempt := 0; attempt < 5; attempt++ {
		if attempt > 0 {
			select {
			case <-ctx.Done():
				return 0, ctx.Err()
			case <-time.After(200 * time.Millisecond):
			}
		}
		var collection privilegeCollection
		if err := c.do(ctx, http.MethodGet, privilegePath(clusterName), query, nil, &collection); err != nil {
			return 0, fmt.Errorf("listing privileges of cluster %q: %w", clusterName, err)
		}
		for _, item := range collection.Items {
			privilege := item.PrivilegeInfo
			if privilege.PermissionName == permissionName &&
				privilege.PrincipalName == principalName &&
				strings.EqualFold(privilege.PrincipalType, principalType) {
				return privilege.PrivilegeID, nil
			}
		}
	}
	return 0, fmt.Errorf("Ambari did not return the new privilege ID and %s/%s was not found on cluster %q",
		principalType, principalName, clusterName)
}

func readPrivilegeResource(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	clusterName, privilegeID, err := parsePrivilegeID(d.Id())
	if err != nil {
		return diag.FromErr(err)
	}
	return readPrivilege(ctx, d, meta.(*client), clusterName, privilegeID, true)
}

func readPrivilege(ctx context.Context, d *schema.ResourceData, c *client, clusterName string, privilegeID int64, allowMissing bool) diag.Diagnostics {
	var response privilegeResponse
	path := privilegePath(clusterName) + "/" + strconv.FormatInt(privilegeID, 10)
	err := c.do(ctx, http.MethodGet, path, nil, nil, &response)
	if errors.Is(err, errNotFound) {
		if allowMissing {
			d.SetId("")
			return nil
		}
		return diag.Errorf("privilege %d on cluster %q disappeared after it was created", privilegeID, clusterName)
	}
	if err != nil {
		return diag.FromErr(fmt.Errorf("reading privilege %d on cluster %q: %w", privilegeID, clusterName, err))
	}

	privilege := response.PrivilegeInfo
	if privilege.PrivilegeID <= 0 {
		return diag.Errorf("Ambari returned incomplete metadata for privilege %d on cluster %q", privilegeID, clusterName)
	}
	for key, value := range map[string]string{
		"cluster_name":     clusterName,
		"privilege_id":     strconv.FormatInt(privilege.PrivilegeID, 10),
		"permission_name":  privilege.PermissionName,
		"permission_label": privilege.PermissionLabel,
		"principal_name":   privilege.PrincipalName,
		"principal_type":   privilege.PrincipalType,
	} {
		if err := d.Set(key, value); err != nil {
			return diag.FromErr(err)
		}
	}
	d.SetId(privilegeStateID(clusterName, privilege.PrivilegeID))
	return nil
}

func deletePrivilege(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	clusterName, privilegeID, err := parsePrivilegeID(d.Id())
	if err != nil {
		return diag.FromErr(err)
	}
	path := privilegePath(clusterName) + "/" + strconv.FormatInt(privilegeID, 10)
	err = meta.(*client).do(ctx, http.MethodDelete, path, nil, nil, nil)
	if err != nil && !errors.Is(err, errNotFound) {
		return diag.FromErr(fmt.Errorf("deleting privilege %d on cluster %q: %w", privilegeID, clusterName, err))
	}
	d.SetId("")
	return nil
}

func privilegesDataSource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"cluster_name": clusterNameField(false),
			"privileges": {
				Type:     schema.TypeList,
				Computed: true,
				Elem: &schema.Resource{
					Schema: map[string]*schema.Schema{
						"privilege_id":     {Type: schema.TypeString, Computed: true},
						"principal_name":   {Type: schema.TypeString, Computed: true},
						"principal_type":   {Type: schema.TypeString, Computed: true},
						"permission_name":  {Type: schema.TypeString, Computed: true},
						"permission_label": {Type: schema.TypeString, Computed: true},
					},
				},
			},
		},
		ReadContext: readPrivileges,
	}
}

func readPrivileges(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	clusterName := d.Get("cluster_name").(string)
	query := url.Values{"fields": {"PrivilegeInfo/*"}}
	var collection privilegeCollection
	if err := c.do(ctx, http.MethodGet, privilegePath(clusterName), query, nil, &collection); err != nil {
		if errors.Is(err, errNotFound) {
			return diag.Errorf("cluster %q not found", clusterName)
		}
		return diag.FromErr(fmt.Errorf("listing privileges of cluster %q: %w", clusterName, err))
	}

	privileges := make([]map[string]interface{}, 0, len(collection.Items))
	for _, item := range collection.Items {
		privilege := item.PrivilegeInfo
		privileges = append(privileges, map[string]interface{}{
			"privilege_id":     strconv.FormatInt(privilege.PrivilegeID, 10),
			"principal_name":   privilege.PrincipalName,
			"principal_type":   privilege.PrincipalType,
			"permission_name":  privilege.PermissionName,
			"permission_label": privilege.PermissionLabel,
		})
	}
	sort.Slice(privileges, func(i, j int) bool {
		left, _ := strconv.ParseInt(privileges[i]["privilege_id"].(string), 10, 64)
		right, _ := strconv.ParseInt(privileges[j]["privilege_id"].(string), 10, 64)
		return left < right
	})
	if err := d.Set("privileges", privileges); err != nil {
		return diag.FromErr(err)
	}
	d.SetId(clusterName)
	return nil
}
