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
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/validation"
)

// configurationSchema describes an Ambari configuration entry such as
// core-site. Ambari represents a blueprint as a list of single-key objects:
// [{"core-site": {"properties": {...}}}].
func configurationSchema(required, forceNew bool) *schema.Schema {
	return &schema.Schema{
		Type:     schema.TypeSet,
		Optional: !required,
		Required: required,
		ForceNew: forceNew,
		Elem: &schema.Resource{
			Schema: map[string]*schema.Schema{
				"type": {Type: schema.TypeString, Required: true, ValidateFunc: validation.StringIsNotWhiteSpace},
				"properties": {
					Type:     schema.TypeMap,
					Optional: true,
					Elem:     &schema.Schema{Type: schema.TypeString},
				},
			},
		},
	}
}

type configurationMap map[string]struct {
	Properties map[string]interface{} `json:"properties"`
}

type blueprintComponent struct {
	Name string `json:"name"`
}

type blueprintHostGroup struct {
	Name           string               `json:"name"`
	Components     []blueprintComponent `json:"components"`
	Configurations []configurationMap   `json:"configurations"`
}

type blueprintResponse struct {
	Blueprints struct {
		BlueprintName string `json:"blueprint_name"`
		StackName     string `json:"stack_name"`
		StackVersion  string `json:"stack_version"`
	} `json:"Blueprints"`
	HostGroups     []blueprintHostGroup `json:"host_groups"`
	Configurations []configurationMap   `json:"configurations"`
}

func blueprintResource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"blueprint_name": {
				Type:     schema.TypeString,
				Required: true,
				ForceNew: true,
				ValidateFunc: func(value interface{}, key string) ([]string, []error) {
					if !clusterNamePattern.MatchString(value.(string)) {
						return nil, []error{fmt.Errorf("%s must contain 1 to 100 letters, digits, underscores, or hyphens", key)}
					}
					return nil, nil
				},
			},
			"stack_name":    {Type: schema.TypeString, Required: true, ForceNew: true, ValidateFunc: validation.StringIsNotWhiteSpace},
			"stack_version": {Type: schema.TypeString, Required: true, ForceNew: true, ValidateFunc: validation.StringIsNotWhiteSpace},
			"host_groups": {
				Type:     schema.TypeSet,
				Required: true,
				ForceNew: true,
				MinItems: 1,
				Elem: &schema.Resource{
					Schema: map[string]*schema.Schema{
						"name": {Type: schema.TypeString, Required: true, ValidateFunc: validation.StringIsNotWhiteSpace},
						"components": {
							Type:     schema.TypeSet,
							Required: true,
							MinItems: 1,
							Elem:     &schema.Schema{Type: schema.TypeString},
						},
						"configurations": configurationSchema(false, false),
					},
				},
			},
			"configurations": configurationSchema(false, true),
		},
		CreateContext: createBlueprint,
		ReadContext:   readBlueprintResource,
		DeleteContext: deleteBlueprint,
		Importer:      &schema.ResourceImporter{StateContext: schema.ImportStatePassthroughContext},
	}
}

func expandConfigurations(value interface{}) []map[string]interface{} {
	var raw []interface{}
	switch typed := value.(type) {
	case []interface{}:
		raw = typed
	case *schema.Set:
		raw = typed.List()
	}
	if len(raw) == 0 {
		return nil
	}
	configurations := make([]map[string]interface{}, 0, len(raw))
	for _, item := range raw {
		entry := item.(map[string]interface{})
		properties := make(map[string]interface{})
		if rawProperties, ok := entry["properties"].(map[string]interface{}); ok {
			for key, value := range rawProperties {
				properties[key] = value
			}
		}
		configurations = append(configurations, map[string]interface{}{
			entry["type"].(string): map[string]interface{}{"properties": properties},
		})
	}
	sort.Slice(configurations, func(i, j int) bool {
		return configurationType(configurations[i]) < configurationType(configurations[j])
	})
	return configurations
}

func configurationType(configuration map[string]interface{}) string {
	for key := range configuration {
		return key
	}
	return ""
}

func flattenConfigurations(raw []configurationMap) []interface{} {
	entries := make([]map[string]interface{}, 0, len(raw))
	for _, configuration := range raw {
		keys := make([]string, 0, len(configuration))
		for key := range configuration {
			keys = append(keys, key)
		}
		sort.Strings(keys)
		for _, key := range keys {
			properties := make(map[string]interface{}, len(configuration[key].Properties))
			for name, value := range configuration[key].Properties {
				if value == nil {
					properties[name] = ""
					continue
				}
				properties[name] = fmt.Sprint(value)
			}
			entries = append(entries, map[string]interface{}{"type": key, "properties": properties})
		}
	}
	sort.Slice(entries, func(i, j int) bool { return entries[i]["type"].(string) < entries[j]["type"].(string) })
	result := make([]interface{}, len(entries))
	for i := range entries {
		result[i] = entries[i]
	}
	return result
}

func flattenBlueprintHostGroups(raw []blueprintHostGroup) []interface{} {
	groups := make([]map[string]interface{}, 0, len(raw))
	for _, group := range raw {
		components := make([]string, 0, len(group.Components))
		for _, component := range group.Components {
			components = append(components, component.Name)
		}
		sort.Strings(components)
		groups = append(groups, map[string]interface{}{
			"name":           group.Name,
			"components":     components,
			"configurations": flattenConfigurations(group.Configurations),
		})
	}
	sort.Slice(groups, func(i, j int) bool { return groups[i]["name"].(string) < groups[j]["name"].(string) })
	result := make([]interface{}, len(groups))
	for i := range groups {
		result[i] = groups[i]
	}
	return result
}

func createBlueprint(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	name := d.Get("blueprint_name").(string)

	hostGroups := make([]map[string]interface{}, 0)
	seen := make(map[string]bool)
	for _, item := range d.Get("host_groups").(*schema.Set).List() {
		group := item.(map[string]interface{})
		groupName := group["name"].(string)
		if seen[groupName] {
			return diag.Errorf("host group %q is declared more than once", groupName)
		}
		seen[groupName] = true
		names := make([]string, 0)
		for _, component := range group["components"].(*schema.Set).List() {
			names = append(names, component.(string))
		}
		sort.Strings(names)
		components := make([]map[string]string, 0, len(names))
		for _, component := range names {
			components = append(components, map[string]string{"name": component})
		}
		hostGroup := map[string]interface{}{"name": groupName, "components": components}
		if configurations := expandConfigurations(group["configurations"]); len(configurations) > 0 {
			hostGroup["configurations"] = configurations
		}
		hostGroups = append(hostGroups, hostGroup)
	}

	payload := map[string]interface{}{
		"Blueprints": map[string]interface{}{
			"blueprint_name": name,
			"stack_name":     d.Get("stack_name").(string),
			"stack_version":  d.Get("stack_version").(string),
		},
		"host_groups": hostGroups,
	}
	if configurations := expandConfigurations(d.Get("configurations")); len(configurations) > 0 {
		payload["configurations"] = configurations
	}

	c := meta.(*client)
	path := "/blueprints/" + url.PathEscape(name)
	if err := c.do(ctx, http.MethodPost, path, nil, payload, nil); err != nil {
		return diag.FromErr(fmt.Errorf("creating blueprint %q: %w", name, err))
	}
	d.SetId(name)
	return readBlueprint(ctx, d, c, name, false)
}

func readBlueprintResource(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	name := d.Id()
	if !clusterNamePattern.MatchString(name) {
		return diag.Errorf("invalid blueprint ID %q", name)
	}
	return readBlueprint(ctx, d, meta.(*client), name, true)
}

func readBlueprint(ctx context.Context, d *schema.ResourceData, c *client, name string, allowMissing bool) diag.Diagnostics {
	var response blueprintResponse
	path := "/blueprints/" + url.PathEscape(name)
	err := c.do(ctx, http.MethodGet, path, nil, nil, &response)
	if errors.Is(err, errNotFound) {
		if allowMissing {
			d.SetId("")
			return nil
		}
		return diag.Errorf("blueprint %q disappeared after it was created", name)
	}
	if err != nil {
		return diag.FromErr(fmt.Errorf("reading blueprint %q: %w", name, err))
	}
	blueprint := response.Blueprints
	if blueprint.BlueprintName != name || blueprint.StackName == "" || blueprint.StackVersion == "" {
		return diag.Errorf("Ambari returned incomplete or unexpected metadata for blueprint %q", name)
	}
	for key, value := range map[string]interface{}{
		"blueprint_name": blueprint.BlueprintName,
		"stack_name":     blueprint.StackName,
		"stack_version":  blueprint.StackVersion,
		"host_groups":    flattenBlueprintHostGroups(response.HostGroups),
		"configurations": flattenConfigurations(response.Configurations),
	} {
		if err := d.Set(key, value); err != nil {
			return diag.FromErr(err)
		}
	}
	d.SetId(blueprint.BlueprintName)
	return nil
}

func deleteBlueprint(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	name := d.Id()
	path := "/blueprints/" + url.PathEscape(name)
	err := meta.(*client).do(ctx, http.MethodDelete, path, nil, nil, nil)
	if err != nil && !errors.Is(err, errNotFound) {
		return diag.FromErr(fmt.Errorf("deleting blueprint %q: %w", name, err))
	}
	d.SetId("")
	return nil
}
