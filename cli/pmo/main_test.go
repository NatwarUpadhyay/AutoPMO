package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func testServer(t *testing.T) *httptest.Server {
	t.Helper()
	mux := http.NewServeMux()
	mux.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, `{"status":"ok","version":"0.2.0","storage":"memory"}`)
	})
	mux.HandleFunc("/api/v1/projects", func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "POST" {
			var body map[string]any
			_ = json.NewDecoder(r.Body).Decode(&body)
			if body["name"] == "" {
				w.WriteHeader(422)
				return
			}
			w.WriteHeader(201)
			io.WriteString(w, `{"id":"p-1","name":"Move","target_env":"azure","timeline_weeks":12,"team_size":4,"risk_assessment":{"score":0.4,"band":"medium","mitigations":["Add buffer weeks."]},"wbs":{"total_effort_hours":480,"phases":[]}}`)
			return
		}
		io.WriteString(w, `[{"id":"p-1","name":"Move","risk_assessment":{"score":0.4,"band":"medium"}}]`)
	})
	mux.HandleFunc("/api/v1/projects/p-1", func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, `{"id":"p-1","name":"Move","target_env":"azure","timeline_weeks":12,"team_size":4,"risk_assessment":{"score":0.4,"band":"medium","mitigations":["Add buffer weeks."]},"wbs":{"total_effort_hours":480,"phases":[{"id":"1.0","name":"Assessment","duration_weeks":2,"effort_hours":96,"tasks":[]}]}}`)
	})
	mux.HandleFunc("/api/v1/projects/p-1/risk", func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, `{"project_id":"p-1","risk_assessment":{"score":0.4,"band":"medium"},"risk_register":[{"id":"RISK-001","description":"Team lacks experience","probability":0.5,"impact":4,"score":2,"severity":"medium","mitigation":"Add mentors."}]}`)
	})
	mux.HandleFunc("/api/v1/models/predict", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("model") != "risk_predictor" {
			w.WriteHeader(400)
			return
		}
		io.WriteString(w, `{"model":"risk_predictor","prediction":{"score":0.55,"band":"high","mitigations":["Split the migration."]}}`)
	})
	return httptest.NewServer(mux)
}

func TestHealth(t *testing.T) {
	srv := testServer(t)
	defer srv.Close()
	if err := run([]string{"--api", srv.URL, "health"}); err != nil {
		t.Fatal(err)
	}
}

func TestCreatePrintsID(t *testing.T) {
	srv := testServer(t)
	defer srv.Close()
	if err := run([]string{"--api", srv.URL, "create", "Move", "--weeks", "12"}); err != nil {
		t.Fatal(err)
	}
}

func TestCreateRequiresName(t *testing.T) {
	srv := testServer(t)
	defer srv.Close()
	if err := run([]string{"--api", srv.URL, "create"}); err == nil {
		t.Fatal("expected error without a name")
	}
}

func TestUnknownCommand(t *testing.T) {
	srv := testServer(t)
	defer srv.Close()
	err := run([]string{"--api", srv.URL, "nope"})
	if err == nil || !strings.Contains(err.Error(), "unknown command") {
		t.Fatalf("unexpected error: %v", err)
	}
}

func TestReportAndPredict(t *testing.T) {
	srv := testServer(t)
	defer srv.Close()
	if err := run([]string{"--api", srv.URL, "report", "p-1"}); err != nil {
		t.Fatal(err)
	}
	if err := run([]string{"--api", srv.URL, "predict", "--complexity", "high"}); err != nil {
		t.Fatal(err)
	}
}

func TestAPIErrorIsReturned(t *testing.T) {
	srv := testServer(t)
	defer srv.Close()
	c := newClient(srv.URL)
	if _, err := c.do("GET", "/missing", nil); err == nil {
		t.Fatal("expected an error")
	}
}
