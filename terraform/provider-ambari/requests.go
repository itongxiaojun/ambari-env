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

var requestStatuses = []string{"PENDING", "IN_PROGRESS", "COMPLETED", "FAILED", "ABORTED", "TIMEDOUT"}

type requestInfo struct {
	ClusterName        string  `json:"cluster_name"`
	ID                 int64   `json:"id"`
	RequestStatus      string  `json:"request_status"`
	ProgressPercent    float64 `json:"progress_percent"`
	RequestContext     string  `json:"request_context"`
	CreateTime         int64   `json:"create_time"`
	StartTime          int64   `json:"start_time"`
	EndTime            int64   `json:"end_time"`
	FailedTaskCount    int64   `json:"failed_task_count"`
	AbortedTaskCount   int64   `json:"aborted_task_count"`
	CompletedTaskCount int64   `json:"completed_task_count"`
	TaskCount          int64   `json:"task_count"`
	QueuedTaskCount    int64   `json:"queued_task_count"`
	TimedOutTaskCount  int64   `json:"timed_out_task_count"`
}

type requestResponse struct {
	Requests requestInfo `json:"Requests"`
}

type requestListResponse struct {
	Items []struct {
		Requests requestInfo `json:"Requests"`
	} `json:"items"`
}

func requestPath(clusterName string, requestID int64) string {
	return "/clusters/" + url.PathEscape(clusterName) + "/requests/" + strconv.FormatInt(requestID, 10)
}

func requestsPath(clusterName string) string {
	return "/clusters/" + url.PathEscape(clusterName) + "/requests"
}

func isTerminalStatus(status string) bool {
	switch strings.ToUpper(status) {
	case "COMPLETED", "FAILED", "ABORTED", "TIMEDOUT":
		return true
	}
	return false
}

func formatRequestTime(value int64) string {
	if value <= 0 {
		return ""
	}
	return time.UnixMilli(value).UTC().Format(time.RFC3339)
}

func ambariRequestDataSource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"cluster_name": clusterNameField(false),
			"request_id": {
				Type:     schema.TypeString,
				Required: true,
				ValidateFunc: func(value interface{}, key string) ([]string, []error) {
					id, err := strconv.ParseInt(value.(string), 10, 64)
					if err != nil || id <= 0 {
						return nil, []error{fmt.Errorf("%s must be a positive request ID", key)}
					}
					return nil, nil
				},
			},
			"status":               {Type: schema.TypeString, Computed: true},
			"progress_percent":     {Type: schema.TypeFloat, Computed: true},
			"request_context":      {Type: schema.TypeString, Computed: true},
			"create_time":          {Type: schema.TypeString, Computed: true},
			"start_time":           {Type: schema.TypeString, Computed: true},
			"end_time":             {Type: schema.TypeString, Computed: true},
			"failed_task_count":    {Type: schema.TypeInt, Computed: true},
			"aborted_task_count":   {Type: schema.TypeInt, Computed: true},
			"completed_task_count": {Type: schema.TypeInt, Computed: true},
			"task_count":           {Type: schema.TypeInt, Computed: true},
			"terminal":             {Type: schema.TypeBool, Computed: true},
		},
		ReadContext: readRequest,
	}
}

func readRequest(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	clusterName := d.Get("cluster_name").(string)
	requestID, _ := strconv.ParseInt(d.Get("request_id").(string), 10, 64)

	var response requestResponse
	query := url.Values{"fields": {"Requests/*"}}
	if err := c.do(ctx, http.MethodGet, requestPath(clusterName, requestID), query, nil, &response); err != nil {
		if errors.Is(err, errNotFound) {
			return diag.Errorf("request %d not found on cluster %q", requestID, clusterName)
		}
		return diag.FromErr(fmt.Errorf("reading request %d on cluster %q: %w", requestID, clusterName, err))
	}

	request := response.Requests
	if request.ID <= 0 {
		return diag.Errorf("Ambari returned incomplete metadata for request %d on cluster %q", requestID, clusterName)
	}
	for key, value := range map[string]interface{}{
		"status":               request.RequestStatus,
		"progress_percent":     request.ProgressPercent,
		"request_context":      request.RequestContext,
		"create_time":          formatRequestTime(request.CreateTime),
		"start_time":           formatRequestTime(request.StartTime),
		"end_time":             formatRequestTime(request.EndTime),
		"failed_task_count":    int(request.FailedTaskCount),
		"aborted_task_count":   int(request.AbortedTaskCount),
		"completed_task_count": int(request.CompletedTaskCount),
		"task_count":           int(request.TaskCount),
		"terminal":             isTerminalStatus(request.RequestStatus),
	} {
		if err := d.Set(key, value); err != nil {
			return diag.FromErr(err)
		}
	}
	d.SetId(clusterName + "/" + strconv.FormatInt(requestID, 10))
	return nil
}

func ambariRequestsDataSource() *schema.Resource {
	return &schema.Resource{
		Schema: map[string]*schema.Schema{
			"cluster_name": clusterNameField(false),
			"status":       {Type: schema.TypeString, Optional: true, ValidateFunc: validation.StringInSlice(requestStatuses, false)},
			"limit":        {Type: schema.TypeInt, Optional: true, Default: 20, ValidateFunc: validation.IntBetween(1, 200)},
			"requests": {
				Type:     schema.TypeList,
				Computed: true,
				Elem: &schema.Resource{
					Schema: map[string]*schema.Schema{
						"request_id":       {Type: schema.TypeString, Computed: true},
						"status":           {Type: schema.TypeString, Computed: true},
						"progress_percent": {Type: schema.TypeFloat, Computed: true},
						"request_context":  {Type: schema.TypeString, Computed: true},
						"create_time":      {Type: schema.TypeString, Computed: true},
						"end_time":         {Type: schema.TypeString, Computed: true},
					},
				},
			},
		},
		ReadContext: readRequests,
	}
}

func readRequests(ctx context.Context, d *schema.ResourceData, meta interface{}) diag.Diagnostics {
	c := meta.(*client)
	clusterName := d.Get("cluster_name").(string)
	limit := d.Get("limit").(int)

	query := url.Values{
		"fields":    {"Requests/id,Requests/request_status,Requests/progress_percent,Requests/request_context,Requests/create_time,Requests/end_time"},
		"page_size": {strconv.Itoa(limit)},
	}
	if status := d.Get("status").(string); status != "" {
		query.Set("Requests/request_status", status)
	}

	var collection requestListResponse
	if err := c.do(ctx, http.MethodGet, requestsPath(clusterName), query, nil, &collection); err != nil {
		if errors.Is(err, errNotFound) {
			return diag.Errorf("cluster %q not found", clusterName)
		}
		return diag.FromErr(fmt.Errorf("listing requests of cluster %q: %w", clusterName, err))
	}

	requests := make([]map[string]interface{}, 0, len(collection.Items))
	for _, item := range collection.Items {
		request := item.Requests
		requests = append(requests, map[string]interface{}{
			"request_id":       strconv.FormatInt(request.ID, 10),
			"status":           request.RequestStatus,
			"progress_percent": request.ProgressPercent,
			"request_context":  request.RequestContext,
			"create_time":      formatRequestTime(request.CreateTime),
			"end_time":         formatRequestTime(request.EndTime),
		})
	}
	sort.Slice(requests, func(i, j int) bool {
		left, _ := strconv.ParseInt(requests[i]["request_id"].(string), 10, 64)
		right, _ := strconv.ParseInt(requests[j]["request_id"].(string), 10, 64)
		return left > right
	})

	if err := d.Set("requests", requests); err != nil {
		return diag.FromErr(err)
	}
	d.SetId(clusterName)
	return nil
}
