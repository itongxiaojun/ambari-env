package main

import (
	"context"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/hashicorp/terraform-plugin-sdk/v2/diag"
	"github.com/hashicorp/terraform-plugin-sdk/v2/helper/schema"
)

func provider() *schema.Provider {
	return &schema.Provider{
		Schema: map[string]*schema.Schema{
			"api_url":  {Type: schema.TypeString, Optional: true, DefaultFunc: schema.EnvDefaultFunc("AMBARI_URL", "")},
			"login":    {Type: schema.TypeString, Optional: true, DefaultFunc: schema.EnvDefaultFunc("AMBARI_LOGIN", "")},
			"password": {Type: schema.TypeString, Optional: true, Sensitive: true, DefaultFunc: schema.EnvDefaultFunc("AMBARI_PASSWORD", "")},
		},
		ResourcesMap: map[string]*schema.Resource{
			"ambari_blueprint":          blueprintResource(),
			"ambari_cluster":            clusterResource(),
			"ambari_cluster_deployment": clusterDeploymentResource(),
			"ambari_privilege":          privilegeResource(),
			"ambari_service":            serviceResource(),
		},
		DataSourcesMap: map[string]*schema.Resource{
			"ambari_cluster":             clusterDataSource(),
			"ambari_hosts":               hostsDataSource(),
			"ambari_privileges":          privilegesDataSource(),
			"ambari_repository_versions": repositoryVersionsDataSource(),
			"ambari_request":             ambariRequestDataSource(),
			"ambari_requests":            ambariRequestsDataSource(),
			"ambari_services":            servicesDataSource(),
			"ambari_stacks":              stacksDataSource(),
			"ambari_stack_versions":      stackVersionsDataSource(),
		},
		ConfigureContextFunc: configure,
	}
}

func configure(_ context.Context, d *schema.ResourceData) (interface{}, diag.Diagnostics) {
	base, err := url.Parse(d.Get("api_url").(string))
	if err != nil || base.Hostname() == "" || (base.Scheme != "http" && base.Scheme != "https") ||
		base.User != nil || base.RawQuery != "" || base.ForceQuery || base.Fragment != "" {
		return nil, diag.Errorf("api_url must be an absolute HTTP(S) URL without credentials, a query, or a fragment")
	}
	path := strings.TrimRight(base.EscapedPath(), "/")
	if !strings.HasSuffix(path, "/api/v1") {
		path += "/api/v1"
	}
	login, password := d.Get("login").(string), d.Get("password").(string)
	if login == "" || password == "" {
		return nil, diag.Errorf("login and password are required")
	}
	if strings.Contains(login, ":") {
		return nil, diag.Errorf("login cannot contain a colon")
	}
	return &client{
		base:     fmt.Sprintf("%s://%s%s", base.Scheme, base.Host, path),
		login:    login,
		password: password,
		http: &http.Client{
			Timeout:       120 * time.Second,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
	}, nil
}
