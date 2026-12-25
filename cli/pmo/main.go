// pmo is a small command-line client for the AutoPMO API.
//
// It uses only the Go standard library.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"
)

const usage = `pmo - AutoPMO command-line client

Usage:
  pmo [--api URL] [--json] <command> [flags]

Commands:
  health                              Check the API
  create <name> [flags]               Create a project (prints the ID)
  list                                List projects
  plan <project-id>                   Show the work breakdown structure
  risk <project-id>                   Show the risk assessment and register
  predict [flags]                     Call risk_predictor without a project
  report <project-id>                 Print a Markdown status report

Flags for create / predict:
  --env azure|aws|gcp|openshift   target environment (default azure)
  --weeks N                       timeline in weeks (default 12)
  --team N                        team size (default 4)
  --complexity low|medium|high    (default medium)
  --experience N                  years of team experience (default 3)
  --budget N                      budget in USD (optional)
  --regulated                     regulated workload (default false)

The API URL defaults to $AUTOPMO_API or http://127.0.0.1:8000.
`

type client struct {
	base string
	http *http.Client
}

type project struct {
	ID             string         `json:"id"`
	Name           string         `json:"name"`
	TargetEnv      string         `json:"target_env"`
	TimelineWeeks  int            `json:"timeline_weeks"`
	TeamSize       int            `json:"team_size"`
	Complexity     string         `json:"complexity"`
	WBS            wbs            `json:"wbs"`
	RiskAssessment riskAssessment `json:"risk_assessment"`
}

type wbs struct {
	TotalEffortHours int `json:"total_effort_hours"`
	Phases           []struct {
		ID             string `json:"id"`
		Name           string `json:"name"`
		DurationWeeks  int    `json:"duration_weeks"`
		EffortHours    int    `json:"effort_hours"`
		Tasks          []struct {
			ID          string `json:"id"`
			Name        string `json:"name"`
			EffortHours int    `json:"effort_hours"`
		} `json:"tasks"`
	} `json:"phases"`
}

type riskAssessment struct {
	Score       float64            `json:"score"`
	Band        string             `json:"band"`
	Factors     map[string]float64 `json:"factors"`
	Mitigations []string           `json:"mitigations"`
}

type riskItem struct {
	ID          string  `json:"id"`
	Description string  `json:"description"`
	Category    string  `json:"category"`
	Probability float64 `json:"probability"`
	Impact      int     `json:"impact"`
	Score       float64 `json:"score"`
	Severity    string  `json:"severity"`
	Mitigation  string  `json:"mitigation"`
}

type riskResponse struct {
	ProjectID      string         `json:"project_id"`
	RiskAssessment riskAssessment `json:"risk_assessment"`
	RiskRegister   []riskItem     `json:"risk_register"`
}

func newClient(base string) *client {
	return &client{base: strings.TrimRight(base, "/"), http: &http.Client{Timeout: 15 * time.Second}}
}

func (c *client) do(method, path string, body any) ([]byte, error) {
	var reader io.Reader
	if body != nil {
		raw, err := json.Marshal(body)
		if err != nil {
			return nil, err
		}
		reader = bytes.NewReader(raw)
	}
	req, err := http.NewRequest(method, c.base+path, reader)
	if err != nil {
		return nil, err
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	res, err := c.http.Do(req)
	if err != nil {
		return nil, fmt.Errorf("cannot reach the API at %s: %w", c.base, err)
	}
	defer res.Body.Close()
	data, _ := io.ReadAll(res.Body)
	if res.StatusCode >= 400 {
		return nil, fmt.Errorf("API error %d: %s", res.StatusCode, strings.TrimSpace(string(data)))
	}
	return data, nil
}

// flag parsing -------------------------------------------------------------

func flagValue(args []string, name, fallback string) string {
	for i := 0; i < len(args)-1; i++ {
		if args[i] == name {
			return args[i+1]
		}
	}
	return fallback
}

func flagInt(args []string, name string, fallback int) int {
	if raw := flagValue(args, name, ""); raw != "" {
		if n, err := strconv.Atoi(raw); err == nil {
			return n
		}
	}
	return fallback
}

func flagFloat(args []string, name string, fallback float64) float64 {
	if raw := flagValue(args, name, ""); raw != "" {
		if f, err := strconv.ParseFloat(raw, 64); err == nil {
			return f
		}
	}
	return fallback
}

func hasFlag(args []string, name string) bool {
	for _, a := range args {
		if a == name {
			return true
		}
	}
	return false
}

func positional(args []string) []string {
	var out []string
	skip := false
	for _, a := range args {
		if skip {
			skip = false
			continue
		}
		if strings.HasPrefix(a, "--") {
			if a != "--regulated" && a != "--json" {
				skip = true
			}
			continue
		}
		out = append(out, a)
	}
	return out
}

// commands -----------------------------------------------------------------

func buildProjectPayload(name string, args []string) map[string]any {
	payload := map[string]any{
		"name":                  name,
		"target_env":            flagValue(args, "--env", "azure"),
		"timeline_weeks":        flagInt(args, "--weeks", 12),
		"team_size":             flagInt(args, "--team", 4),
		"complexity":            flagValue(args, "--complexity", "medium"),
		"team_experience_years": flagFloat(args, "--experience", 3),
		"regulated":             hasFlag(args, "--regulated"),
	}
	if raw := flagValue(args, "--budget", ""); raw != "" {
		if b, err := strconv.ParseFloat(raw, 64); err == nil {
			payload["budget"] = b
		}
	}
	return payload
}

func printProject(p project) {
	fmt.Printf("Project %s  (%s, %d weeks, team of %d)\n", p.Name, p.TargetEnv, p.TimelineWeeks, p.TeamSize)
	fmt.Printf("Risk: %.2f (%s)\n\n", p.RiskAssessment.Score, strings.ToUpper(p.RiskAssessment.Band))
	fmt.Printf("Phases (total %d h):\n", p.WBS.TotalEffortHours)
	for _, phase := range p.WBS.Phases {
		fmt.Printf("  %-4s %-12s %2d weeks  %4d h\n", phase.ID, phase.Name, phase.DurationWeeks, phase.EffortHours)
	}
	fmt.Println("\nMitigations:")
	for _, m := range p.RiskAssessment.Mitigations {
		fmt.Printf("  - %s\n", m)
	}
}

func printReport(p project, risks []riskItem) {
	fmt.Printf("# Delivery report: %s\n\n", p.Name)
	fmt.Printf("- Target environment: %s\n- Timeline: %d weeks\n- Team size: %d\n", p.TargetEnv, p.TimelineWeeks, p.TeamSize)
	fmt.Printf("- Risk score: %.2f (%s)\n- Total effort: %d hours\n\n", p.RiskAssessment.Score, p.RiskAssessment.Band, p.WBS.TotalEffortHours)

	fmt.Print("## Phases\n\n")
	fmt.Println("| Phase | Weeks | Effort (h) |")
	fmt.Println("| --- | --- | --- |")
	for _, phase := range p.WBS.Phases {
		fmt.Printf("| %s %s | %d | %d |\n", phase.ID, phase.Name, phase.DurationWeeks, phase.EffortHours)
	}

	fmt.Print("\n## Risk register\n\n")
	fmt.Println("| ID | Risk | Prob. | Impact | Score | Severity | Mitigation |")
	fmt.Println("| --- | --- | --- | --- | --- | --- | --- |")
	for _, r := range risks {
		fmt.Printf("| %s | %s | %.2f | %d | %.2f | %s | %s |\n", r.ID, r.Description, r.Probability, r.Impact, r.Score, r.Severity, r.Mitigation)
	}

	fmt.Print("\n## Mitigations\n\n")
	for _, m := range p.RiskAssessment.Mitigations {
		fmt.Printf("- %s\n", m)
	}
}

func run(args []string) error {
	api := os.Getenv("AUTOPMO_API")
	if api == "" {
		api = "http://127.0.0.1:8000"
	}
	jsonOut := false
	var rest []string
	for i := 0; i < len(args); i++ {
		switch args[i] {
		case "--api":
			if i+1 < len(args) {
				api = args[i+1]
				i++
			}
		case "--json":
			jsonOut = true
		case "-h", "--help", "help":
			fmt.Print(usage)
			return nil
		default:
			rest = append(rest, args[i])
		}
	}
	if len(rest) == 0 {
		fmt.Print(usage)
		return fmt.Errorf("no command given")
	}
	c := newClient(api)
	cmd := rest[0]
	cmdArgs := rest[1:]
	pos := positional(cmdArgs)

	emit := func(v any, data []byte) error {
		if jsonOut {
			fmt.Println(strings.TrimSpace(string(data)))
			return nil
		}
		_ = v
		return nil
	}

	switch cmd {
	case "health":
		data, err := c.do("GET", "/health", nil)
		if err != nil {
			return err
		}
		if jsonOut {
			fmt.Println(strings.TrimSpace(string(data)))
			return nil
		}
		var h struct {
			Status  string `json:"status"`
			Version string `json:"version"`
			Storage string `json:"storage"`
		}
		_ = json.Unmarshal(data, &h)
		fmt.Printf("AutoPMO API %s: %s (storage: %s)\n", h.Version, h.Status, h.Storage)
		return nil

	case "create":
		if len(pos) == 0 {
			return fmt.Errorf("create needs a project name")
		}
		data, err := c.do("POST", "/api/v1/projects", buildProjectPayload(pos[0], cmdArgs))
		if err != nil {
			return err
		}
		if jsonOut {
			fmt.Println(strings.TrimSpace(string(data)))
			return nil
		}
		var p project
		_ = json.Unmarshal(data, &p)
		fmt.Println(p.ID)
		return nil

	case "list":
		data, err := c.do("GET", "/api/v1/projects", nil)
		if err != nil {
			return err
		}
		if jsonOut {
			fmt.Println(strings.TrimSpace(string(data)))
			return nil
		}
		var projects []project
		_ = json.Unmarshal(data, &projects)
		if len(projects) == 0 {
			fmt.Println("No projects yet. Create one with: pmo create \"My migration\"")
			return nil
		}
		fmt.Printf("%-36s  %-10s  %s\n", "ID", "RISK", "NAME")
		for _, p := range projects {
			fmt.Printf("%-36s  %-10s  %s\n", p.ID, p.RiskAssessment.Band, p.Name)
		}
		return nil

	case "plan":
		if len(pos) == 0 {
			return fmt.Errorf("plan needs a project id")
		}
		data, err := c.do("POST", "/api/v1/projects/"+url.PathEscape(pos[0])+"/plan", nil)
		if err != nil {
			return err
		}
		if jsonOut {
			fmt.Println(strings.TrimSpace(string(data)))
			return nil
		}
		var res struct {
			WBS wbs `json:"wbs"`
		}
		_ = json.Unmarshal(data, &res)
		fmt.Printf("Work breakdown (total %d h):\n", res.WBS.TotalEffortHours)
		for _, phase := range res.WBS.Phases {
			fmt.Printf("\n%s %s (%d weeks, %d h)\n", phase.ID, phase.Name, phase.DurationWeeks, phase.EffortHours)
			for _, task := range phase.Tasks {
				fmt.Printf("  %-5s %-38s %4d h\n", task.ID, task.Name, task.EffortHours)
			}
		}
		return nil

	case "risk":
		if len(pos) == 0 {
			return fmt.Errorf("risk needs a project id (or use 'predict')")
		}
		data, err := c.do("POST", "/api/v1/projects/"+url.PathEscape(pos[0])+"/risk", nil)
		if err != nil {
			return err
		}
		if jsonOut {
			fmt.Println(strings.TrimSpace(string(data)))
			return nil
		}
		var res riskResponse
		_ = json.Unmarshal(data, &res)
		fmt.Printf("Risk score: %.2f (%s)\n\n", res.RiskAssessment.Score, strings.ToUpper(res.RiskAssessment.Band))
		for _, r := range res.RiskRegister {
			fmt.Printf("  %s [%s] %.2f  %s\n      -> %s\n", r.ID, r.Severity, r.Score, r.Description, r.Mitigation)
		}
		return nil

	case "predict":
		q := url.Values{}
		q.Set("model", "risk_predictor")
		q.Set("complexity", flagValue(cmdArgs, "--complexity", "medium"))
		q.Set("team_experience_years", flagValue(cmdArgs, "--experience", "3"))
		q.Set("timeline_weeks", flagValue(cmdArgs, "--weeks", "12"))
		q.Set("regulated", strconv.FormatBool(hasFlag(cmdArgs, "--regulated")))
		if raw := flagValue(cmdArgs, "--budget", ""); raw != "" {
			q.Set("budget", raw)
		}
		data, err := c.do("GET", "/api/v1/models/predict?"+q.Encode(), nil)
		if err != nil {
			return err
		}
		if jsonOut {
			fmt.Println(strings.TrimSpace(string(data)))
			return nil
		}
		var res struct {
			Prediction riskAssessment `json:"prediction"`
		}
		_ = json.Unmarshal(data, &res)
		fmt.Printf("Risk score: %.2f (%s)\n", res.Prediction.Score, strings.ToUpper(res.Prediction.Band))
		for _, m := range res.Prediction.Mitigations {
			fmt.Printf("  - %s\n", m)
		}
		return nil

	case "report":
		if len(pos) == 0 {
			return fmt.Errorf("report needs a project id")
		}
		projData, err := c.do("GET", "/api/v1/projects/"+url.PathEscape(pos[0]), nil)
		if err != nil {
			return err
		}
		riskData, err := c.do("POST", "/api/v1/projects/"+url.PathEscape(pos[0])+"/risk", nil)
		if err != nil {
			return err
		}
		if jsonOut {
			fmt.Printf("{\"project\":%s,\"risk\":%s}\n", strings.TrimSpace(string(projData)), strings.TrimSpace(string(riskData)))
			return nil
		}
		var p project
		var r riskResponse
		_ = json.Unmarshal(projData, &p)
		_ = json.Unmarshal(riskData, &r)
		printReport(p, r.RiskRegister)
		return nil

	default:
		_ = emit
		return fmt.Errorf("unknown command %q (run 'pmo --help')", cmd)
	}
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
}
