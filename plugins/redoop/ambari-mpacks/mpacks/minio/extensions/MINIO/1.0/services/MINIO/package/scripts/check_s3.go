// Licensed to the Apache Software Foundation (ASF) under one
// or more contributor license agreements. See the NOTICE file
// distributed with this work for additional information
// regarding copyright ownership. The ASF licenses this file
// to you under the Apache License, Version 2.0 (the
// "License"); you may not use this file except in compliance
// with the License. You may obtain a copy of the License at
//
// http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/minio/minio/pkg/madmin"
	"github.com/minio/minio-go/v7"
	"github.com/minio/minio-go/v7/pkg/credentials"
)

type request struct {
	SchemaVersion int      `json:"schema_version"`
	ExecutionID   string   `json:"execution_id"`
	Operation     string   `json:"operation"`
	Endpoints     []string `json:"endpoints"`
	AccessKey     string   `json:"access_key"`
	SecretKey     string   `json:"secret_key"`
	TLS           bool     `json:"tls"`
}

type node struct {
	Endpoint string `json:"endpoint"`
	State    string `json:"state"`
	Version  string `json:"version"`
	Commit   string `json:"commit"`
	Pool     int    `json:"pool"`
	Drives   int    `json:"drives"`
}

type backend struct {
	BackendType    string `json:"backendType"`
	OnlineDisks    int    `json:"onlineDisks"`
	OfflineDisks   int    `json:"offlineDisks"`
	StandardParity int    `json:"standardSCParity"`
	RRSParity      int    `json:"rrSCParity"`
}

type reader struct {
	Endpoint string `json:"endpoint"`
	Status   string `json:"status"`
	SHA256   string `json:"sha256"`
	Error    string `json:"error,omitempty"`
}

type result struct {
	SchemaVersion int      `json:"schema_version"`
	ExecutionID   string   `json:"execution_id"`
	Operation     string   `json:"operation"`
	Outcome       string   `json:"outcome"`
	Stage         string   `json:"stage"`
	Bucket        string   `json:"bucket,omitempty"`
	Object        string   `json:"object,omitempty"`
	SHA256        string   `json:"sha256,omitempty"`
	Cleanup       bool     `json:"cleanup"`
	Writer        string   `json:"writer,omitempty"`
	Readers       []reader `json:"readers,omitempty"`
	Nodes         []node   `json:"nodes,omitempty"`
	Backend       *backend `json:"backend,omitempty"`
	Error         string   `json:"error,omitempty"`
}

func intFrom(value interface{}) int {
	switch item := value.(type) {
	case float64:
		return int(item)
	case int:
		return item
	case int64:
		return int(item)
	case json.Number:
		result, _ := item.Int64()
		return int(result)
	case string:
		result, _ := strconv.Atoi(item)
		return result
	default:
		return 0
	}
}

func serverNodes(info madmin.InfoMessage) []node {
	nodes := make([]node, 0, len(info.Servers))
	for _, server := range info.Servers {
		nodes = append(nodes, node{
			Endpoint: server.Endpoint,
			State:    server.State,
			Version:  server.Version,
			Commit:   server.CommitID,
			Pool:     server.PoolNumber,
			Drives:   len(server.Disks),
		})
	}
	return nodes
}

func adminBackend(value interface{}) *backend {
	raw, ok := value.(map[string]interface{})
	if !ok {
		return nil
	}
	return &backend{
		BackendType:    fmt.Sprint(raw["backendType"]),
		OnlineDisks:    intFrom(raw["onlineDisks"]),
		OfflineDisks:   intFrom(raw["offlineDisks"]),
		StandardParity: intFrom(raw["standardSCParity"]),
		RRSParity:      intFrom(raw["rrSCParity"]),
	}
}

func adminInfo(input request) ([]node, *backend, error) {
	var lastErr error
	for _, endpoint := range input.Endpoints {
		if strings.TrimSpace(endpoint) == "" {
			continue
		}
		client, err := madmin.New(endpoint, input.AccessKey, input.SecretKey, input.TLS)
		if err != nil {
			lastErr = err
			continue
		}
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		info, err := client.ServerInfo(ctx)
		cancel()
		if err != nil {
			lastErr = err
			continue
		}
		return serverNodes(info), adminBackend(info.Backend), nil
	}
	if lastErr == nil {
		lastErr = fmt.Errorf("no admin endpoint was configured")
	}
	return nil, nil, lastErr
}

func checkS3(input request, observed *result) {
	clients := make(map[string]*minio.Client, len(input.Endpoints))
	for _, endpoint := range input.Endpoints {
		client, err := minio.New(endpoint, &minio.Options{
			Creds:  credentials.NewStaticV4(input.AccessKey, input.SecretKey, ""),
			Secure: input.TLS,
		})
		if err != nil {
			observed.Outcome = "UNRESOLVED"
			observed.Stage = "client"
			observed.Error = "S3 client creation failed: " + endpoint
			return
		}
		clients[endpoint] = client
	}
	writer := input.Endpoints[0]
	observed.Writer = writer
	observed.Object = "probe"
	unique := make([]byte, 16)
	if _, err := rand.Read(unique); err != nil {
		observed.Outcome = "UNRESOLVED"
		observed.Stage = "client"
		return
	}
	observed.Bucket = "ambari-mpack-" + hex.EncodeToString(unique)
	payload := []byte("ambari-mpack:" + input.ExecutionID + ":" + hex.EncodeToString(unique))
	digest := sha256.Sum256(payload)
	observed.SHA256 = hex.EncodeToString(digest[:])
	client := clients[writer]
	observed.Stage = "create"
	if err := client.MakeBucket(context.Background(), observed.Bucket, minio.MakeBucketOptions{}); err != nil {
		observed.Outcome = "UNRESOLVED"
		observed.Error = "bucket creation failed on " + writer
		return
	}
	defer func() {
		removeObject := client.RemoveObject(context.Background(), observed.Bucket, observed.Object,
			minio.RemoveObjectOptions{})
		removeBucket := client.RemoveBucket(context.Background(), observed.Bucket)
		observed.Cleanup = removeObject == nil && removeBucket == nil
		if !observed.Cleanup {
			observed.Outcome = "UNRESOLVED"
			observed.Stage = "cleanup"
		}
	}()
	observed.Stage = "write"
	if _, err := client.PutObject(context.Background(), observed.Bucket, observed.Object,
		bytes.NewReader(payload), int64(len(payload)), minio.PutObjectOptions{}); err != nil {
		observed.Outcome = "UNRESOLVED"
		observed.Error = "object write failed on " + writer
		return
	}
	readers := input.Endpoints[1:]
	if len(readers) == 0 {
		readers = input.Endpoints
	}
	observed.Stage = "read"
	failed := false
	for _, endpoint := range readers {
		item := reader{Endpoint: endpoint, Status: "failed"}
		object, err := clients[endpoint].GetObject(context.Background(), observed.Bucket,
			observed.Object, minio.GetObjectOptions{})
		if err != nil {
			item.Error = "get object failed"
			observed.Readers = append(observed.Readers, item)
			failed = true
			continue
		}
		got, err := io.ReadAll(io.LimitReader(object, 1024))
		closeErr := object.Close()
		if err != nil || closeErr != nil {
			item.Error = "read object failed"
			observed.Readers = append(observed.Readers, item)
			failed = true
			continue
		}
		item.SHA256 = sha256Hex(got)
		if !bytes.Equal(got, payload) {
			item.Error = "object content differs"
			observed.Readers = append(observed.Readers, item)
			failed = true
			continue
		}
		item.Status = "ok"
		observed.Readers = append(observed.Readers, item)
	}
	if failed {
		observed.Outcome = "UNRESOLVED"
		observed.Error = "cross-node object read failed"
		return
	}
	observed.Stage = "verified"
	observed.Outcome = "APPLIED"
}

func sha256Hex(value []byte) string {
	digest := sha256.Sum256(value)
	return hex.EncodeToString(digest[:])
}

func check(input request) result {
	observed := result{SchemaVersion: input.SchemaVersion, ExecutionID: input.ExecutionID,
		Operation: input.Operation, Outcome: "UNRESOLVED", Cleanup: true}
	nodes, adminBackend, err := adminInfo(input)
	if err != nil {
		observed.Stage = "info"
		observed.Error = "admin information request failed"
		return observed
	}
	observed.Nodes = nodes
	observed.Backend = adminBackend
	if input.Operation == "info" {
		observed.Outcome = "APPLIED"
		observed.Stage = "info"
		return observed
	}
	checkS3(input, &observed)
	return observed
}

func main() {
	if len(os.Args) != 3 {
		os.Exit(2)
	}
	file, err := os.Open(os.Args[1])
	if err != nil {
		os.Exit(2)
	}
	defer file.Close()
	decoder := json.NewDecoder(io.LimitReader(file, 16384))
	decoder.DisallowUnknownFields()
	var input request
	if decoder.Decode(&input) != nil || input.SchemaVersion != 2 ||
		(input.Operation != "info" && input.Operation != "s3") ||
		len(input.Endpoints) == 0 || input.AccessKey == "" || input.SecretKey == "" {
		os.Exit(2)
	}
	parsed, err := uuid.Parse(input.ExecutionID)
	if err != nil || parsed.String() != input.ExecutionID {
		os.Exit(2)
	}
	seen := map[string]bool{}
	for _, endpoint := range input.Endpoints {
		if strings.TrimSpace(endpoint) == "" || seen[endpoint] {
			os.Exit(2)
		}
		seen[endpoint] = true
	}
	observed := check(input)
	output, err := os.OpenFile(os.Args[2], os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		os.Exit(2)
	}
	if json.NewEncoder(output).Encode(observed) != nil || output.Close() != nil {
		os.Exit(2)
	}
	if observed.Outcome != "APPLIED" {
		os.Exit(1)
	}
}
