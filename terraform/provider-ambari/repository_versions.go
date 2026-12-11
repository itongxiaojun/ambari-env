package main

import (
	"context"
	"fmt"
	"net/http"
	"net/url"
	"sort"
	"strconv"

	"github.com/hashicorp/terraform-plugin-sdk/v2/diag"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/validation"
)

type repositoryVersionSummaryCollection struct {
	Items []struct {
		RepositoryVersions struct {
			ID           int64  `json:"id"`
			StackName    string `json:"stack_name"`
			StackVersion string `json:"stack_version"`
		} `json:"RepositoryVersions"`
	} `json:"items"`
}

type repositoryVersionResponse struct {
	RepositoryVersions struct {
		ID                int64  `json:"id"`
		DisplayName       string `json:"display_name"`
		RepositoryVersion string `json:"repository_version"`
	} `json:"RepositoryVersions"`
}

func repositoryVersionsDataSource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"stack_name":    {Type: schema.TypeString, Required: true, ValidateFunc: validation.StringIsNotWhiteSpace},
			"stack_version": {Type: schema.TypeString, Required: true, ValidateFunc: validation.StringIsNotWhiteSpace},
			"repository_versions": {
				Type:     schema.TypeList,
				Computed: true,
				Elem: &schema.Resource{
					Schema: map[string]*schema.Schema{
						"id":           {Type: schema.TypeString, Computed: true},
						"display_name": {Type: schema.TypeString, Computed: true},
						"version":      {Type: schema.TypeString, Computed: true},
					},
				},
			},
		},
		ReadContext: readRepositoryVersions,
	}
}

func readRepositoryVersions(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	stackName := d.Get("stack_name").(string)
	stackVersion := d.Get("stack_version").(string)
	basePath := "/stacks/" + url.PathEscape(stackName) + "/versions/" + url.PathEscape(stackVersion) + "/repository_versions"

	var collection repositoryVersionSummaryCollection
	if err := c.do(ctx, http.MethodGet, basePath, nil, nil, &collection); err != nil {
		return diag.FromErr(fmt.Errorf("listing repository versions of %s-%s: %w", stackName, stackVersion, err))
	}

	versions := make([]map[string]interface{}, 0, len(collection.Items))
	for _, item := range collection.Items {
		id := item.RepositoryVersions.ID
		if id <= 0 {
			return diag.Errorf("Ambari returned a repository version without an ID for %s-%s", stackName, stackVersion)
		}
		var detail repositoryVersionResponse
		path := basePath + "/" + strconv.FormatInt(id, 10)
		if err := c.do(ctx, http.MethodGet, path, nil, nil, &detail); err != nil {
			return diag.FromErr(fmt.Errorf("reading repository version %d of %s-%s: %w", id, stackName, stackVersion, err))
		}
		versions = append(versions, map[string]interface{}{
			"id":           strconv.FormatInt(id, 10),
			"display_name": detail.RepositoryVersions.DisplayName,
			"version":      detail.RepositoryVersions.RepositoryVersion,
		})
	}
	sort.Slice(versions, func(i, j int) bool {
		left, _ := strconv.ParseInt(versions[i]["id"].(string), 10, 64)
		right, _ := strconv.ParseInt(versions[j]["id"].(string), 10, 64)
		return left < right
	})

	if err := d.Set("repository_versions", versions); err != nil {
		return diag.FromErr(err)
	}
	d.SetId(stackName + "-" + stackVersion)
	return nil
}
