package main

import (
	"context"
	"fmt"
	"net/http"
	"net/url"
	"sort"

	"github.com/hashicorp/terraform-plugin-sdk/v2/diag"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

type stackCollection struct {
	Items []struct {
		Stacks struct {
			StackName string `json:"stack_name"`
		} `json:"Stacks"`
	} `json:"items"`
}

type stackVersionCollection struct {
	Items []struct {
		Versions struct {
			StackVersion string `json:"stack_version"`
		} `json:"Versions"`
	} `json:"items"`
}

func stacksDataSource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"stacks": {
				Type:     schema.TypeList,
				Computed: true,
				Elem: &schema.Resource{
					Schema: map[string]*schema.Schema{
						"name": {Type: schema.TypeString, Computed: true},
						"versions": {
							Type:     schema.TypeList,
							Computed: true,
							Elem:     &schema.Schema{Type: schema.TypeString},
						},
					},
				},
			},
		},
		ReadContext: readStacks,
	}
}

func readStacks(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	var collection stackCollection
	if err := c.do(ctx, http.MethodGet, "/stacks", nil, nil, &collection); err != nil {
		return diag.FromErr(fmt.Errorf("listing stacks: %w", err))
	}

	stacks := make([]map[string]interface{}, 0, len(collection.Items))
	for _, item := range collection.Items {
		name := item.Stacks.StackName
		if name == "" {
			return diag.Errorf("Ambari returned a stack without a name")
		}
		var versions stackVersionCollection
		path := "/stacks/" + url.PathEscape(name) + "/versions"
		if err := c.do(ctx, http.MethodGet, path, nil, nil, &versions); err != nil {
			return diag.FromErr(fmt.Errorf("listing versions of stack %q: %w", name, err))
		}
		list := make([]string, 0, len(versions.Items))
		for _, version := range versions.Items {
			if value := version.Versions.StackVersion; value != "" {
				list = append(list, value)
			}
		}
		sort.Strings(list)
		stacks = append(stacks, map[string]interface{}{"name": name, "versions": list})
	}
	sort.Slice(stacks, func(i, j int) bool { return stacks[i]["name"].(string) < stacks[j]["name"].(string) })

	if err := d.Set("stacks", stacks); err != nil {
		return diag.FromErr(err)
	}
	d.SetId("stacks")
	return nil
}
