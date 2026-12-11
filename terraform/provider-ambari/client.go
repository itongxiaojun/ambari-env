package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
)

var (
	errClusterMissing = errors.New("cluster not found")
	errNotFound       = errors.New("not found")
)

const maxResponseBytes = 8 << 20

type client struct {
	base, login, password string
	http                  *http.Client
}

type clusterResponse struct {
	Cluster struct {
		Name              string `json:"cluster_name"`
		ID                int64  `json:"cluster_id"`
		Version           string `json:"version"`
		ProvisioningState string `json:"provisioning_state"`
		SecurityType      string `json:"security_type"`
	} `json:"Clusters"`
}

// do sends a request to an Ambari API path that starts with "/" under the
// configured API base. A non-nil payload is JSON encoded and a non-nil result
// is decoded from the JSON response. A 404 response yields errNotFound.
func (c *client) do(ctx context.Context, method, path string, query url.Values, payload, result interface{}) error {
	_, err := c.execute(ctx, method, path, query, payload, result)
	return err
}

// execute behaves like do but also returns the HTTP response so callers can
// read headers such as Location. The response body is already closed.
func (c *client) execute(ctx context.Context, method, path string, query url.Values, payload, result interface{}) (*http.Response, error) {
	var body io.Reader
	if payload != nil {
		data, err := json.Marshal(payload)
		if err != nil {
			return nil, err
		}
		body = bytes.NewReader(data)
	}

	endpoint := c.base + path
	if len(query) > 0 {
		endpoint += "?" + query.Encode()
	}
	req, err := http.NewRequestWithContext(ctx, method, endpoint, body)
	if err != nil {
		return nil, err
	}
	req.SetBasicAuth(c.login, c.password)
	req.Header.Set("X-Requested-By", "terraform-provider-ambari")
	// The deployed Ambari 3.1.0 build rejects a bare "application/json" Accept
	// header with HTTP 406, while accepting JSON when */* is also advertised.
	req.Header.Set("Accept", "application/json, */*")
	if payload != nil {
		req.Header.Set("Content-Type", "application/json")
	}

	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusNotFound {
		return resp, errNotFound
	}
	switch resp.StatusCode {
	case http.StatusOK, http.StatusCreated, http.StatusAccepted, http.StatusNoContent:
		if result == nil {
			return resp, nil
		}
		if err := json.NewDecoder(io.LimitReader(resp.Body, maxResponseBytes)).Decode(result); err != nil {
			if errors.Is(err, io.EOF) {
				return resp, nil
			}
			return resp, fmt.Errorf("decoding Ambari %s %s response: %w", method, path, err)
		}
		return resp, nil
	default:
		detail, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
		if message := strings.TrimSpace(string(detail)); message != "" {
			return resp, fmt.Errorf("Ambari %s %s returned HTTP %d: %s", method, path, resp.StatusCode, message)
		}
		return resp, fmt.Errorf("Ambari %s %s returned HTTP %d", method, path, resp.StatusCode)
	}
}

func (c *client) cluster(ctx context.Context, method, name string, payload, result interface{}) error {
	endpoint := "/clusters/" + url.PathEscape(name)
	var query url.Values
	if method == http.MethodGet {
		query = url.Values{"fields": {"Clusters/cluster_name,Clusters/cluster_id,Clusters/version,Clusters/provisioning_state,Clusters/security_type"}}
	}
	err := c.do(ctx, method, endpoint, query, payload, result)
	if method != http.MethodPost && errors.Is(err, errNotFound) {
		return errClusterMissing
	}
	return err
}
