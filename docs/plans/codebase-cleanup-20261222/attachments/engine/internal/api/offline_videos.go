package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"

	"github.com/cyberverse/server/internal/character"
)

const (
	offlineVideoRootName                        = "offline_videos"
	defaultBaiduXilingOfflineTTSPerson          = "LMV_10578"
	defaultBaiduXilingOfflineBackgroundImageURL = "https://meta-human-editor-test.cdn.bcebos.com/17f8e526-1530-48ab-b02a-1c6138e1da1e/ffda0bfd-a0f5-49cc-bff4-1501ac1aa155/defaultBg.png"
)

var offlineVideoMu sync.Mutex

type offlineVideoJob struct {
	ID              string `json:"id"`
	CharacterID     string `json:"character_id"`
	Title           string `json:"title"`
	Provider        string `json:"provider,omitempty"`
	InputType       string `json:"input_type"`
	Text            string `json:"text,omitempty"`
	Status          string `json:"status"`
	Stage           string `json:"stage,omitempty"`
	Message         string `json:"message,omitempty"`
	Progress        int    `json:"progress"`
	Error           string `json:"error,omitempty"`
	AudioFilename   string `json:"audio_filename,omitempty"`
	VideoFilename   string `json:"video_filename,omitempty"`
	RemoteVideoURL  string `json:"remote_video_url,omitempty"`
	BaiduTaskID     string `json:"baidu_task_id,omitempty"`
	DurationMS      int    `json:"duration_ms,omitempty"`
	Width           int    `json:"width,omitempty"`
	Height          int    `json:"height,omitempty"`
	FPS             int    `json:"fps,omitempty"`
	FrameCount      int    `json:"frame_count,omitempty"`
	AudioSampleRate int    `json:"audio_sample_rate,omitempty"`
	CreatedAt       string `json:"created_at"`
	UpdatedAt       string `json:"updated_at"`
	FinishedAt      string `json:"finished_at,omitempty"`
}

type offlineVideoJobResponse struct {
	offlineVideoJob
	VideoURL string `json:"video_url,omitempty"`
}

type updateOfflineVideoRequest struct {
	Title string `json:"title"`
}

type baiduXilingOfflineVideoRunInput struct {
	JobID           string
	CharacterID     string
	FigureID        string
	TemplateID      string
	InputType       string
	Text            string
	Title           string
	OutputPath      string
	Width           int
	Height          int
	BaiduVideoInput baiduXilingAdvancedVideoSubmitInput
}

type baiduXilingOfflineVideoOptions struct {
	Width              int
	Height             int
	Transparent        bool
	TTSPerson          string
	TTSLan             string
	TTSSpeed           string
	TTSVolume          string
	TTSPitch           string
	BackgroundImageURL string
	AutoAnimoji        bool
	CallbackURL        string
}

func (r *Router) handleListOfflineVideos(w http.ResponseWriter, req *http.Request) {
	jobs, err := r.listOfflineVideoJobs(req.PathValue("id"))
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"videos": jobs})
}

func (r *Router) handleCreateOfflineVideo(w http.ResponseWriter, req *http.Request) {
	if r.orch == nil {
		writeJSON(w, http.StatusServiceUnavailable, ErrorResponse{Error: "orchestrator is not configured"})
		return
	}
	characterID := req.PathValue("id")
	ch, err := r.charStore.Get(characterID)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}

	req.Body = http.MaxBytesReader(w, req.Body, 96<<20)
	if err := req.ParseMultipartForm(96 << 20); err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid form data: " + err.Error()})
		return
	}

	inputType := strings.ToLower(strings.TrimSpace(req.FormValue("input_type")))
	text := strings.TrimSpace(req.FormValue("text"))
	if inputType == "" {
		if text != "" {
			inputType = "text"
		} else {
			inputType = "audio"
		}
	}
	if inputType != "text" && inputType != "audio" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "input_type must be text or audio"})
		return
	}
	if inputType == "text" && text == "" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "text input is required"})
		return
	}
	if ch.AvatarBackend == character.AvatarBackendBaiduXiling {
		r.handleCreateBaiduXilingOfflineVideo(w, req, ch, inputType, text)
		return
	}

	if ch.AvatarBackend != character.AvatarBackendBaiduXiling {
		// The realtime avatar runtime that generated local-avatar videos is
		// retired (2026-12 cleanup); offline video is Baidu-Xiling-only.
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "offline video requires a baidu_xiling character"})
		return
	}

	root, err := r.offlineVideoRoot(characterID)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	jobID := uuid.NewString()
	jobDir := filepath.Join(root, jobID)
	if err := os.MkdirAll(jobDir, 0755); err != nil {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: err.Error()})
		return
	}
	_ = jobDir
	r.handleCreateBaiduXilingOfflineVideo(w, req, ch, inputType, text)
}

func (r *Router) handleCreateBaiduXilingOfflineVideo(w http.ResponseWriter, req *http.Request, ch *character.Character, inputType, text string) {
	if ch == nil || ch.BaiduXiling == nil || strings.TrimSpace(ch.BaiduXiling.FigureID) == "" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "Baidu Xiling figure_id is required"})
		return
	}
	appID := strings.TrimSpace(os.Getenv("BAIDU_XILING_APP_ID"))
	appKey := strings.TrimSpace(os.Getenv("BAIDU_XILING_APP_KEY"))
	if appID == "" || appKey == "" {
		writeJSON(w, http.StatusServiceUnavailable, ErrorResponse{Error: "Baidu Xiling credentials are not configured"})
		return
	}
	templateID := baiduXilingOfflineTemplateID()
	driveType := "TEXT"
	if inputType == "audio" {
		driveType = "VOICE"
	}

	root, err := r.offlineVideoRoot(ch.ID)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	jobID := uuid.NewString()
	jobDir := filepath.Join(root, jobID)
	if err := os.MkdirAll(jobDir, 0755); err != nil {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: err.Error()})
		return
	}

	inputAudioURL := ""
	if inputType == "audio" {
		inputAudioURL, err = baiduXilingInputAudioURLFromRequest(req)
		if err != nil {
			writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: err.Error()})
			return
		}
	}

	now := time.Now().UTC().Format(time.RFC3339)
	title := strings.TrimSpace(req.FormValue("title"))
	if title == "" {
		title = defaultOfflineVideoTitle()
	}
	videoOptions := baiduXilingOfflineVideoOptionsFromRequest(req, ch)
	job := &offlineVideoJob{
		ID:          jobID,
		CharacterID: ch.ID,
		Title:       title,
		Provider:    character.AvatarBackendBaiduXiling,
		InputType:   inputType,
		Text:        text,
		Status:      "queued",
		Stage:       "queued",
		Message:     "Queued for Baidu Xiling cloud synthesis",
		Progress:    0,
		Width:       videoOptions.Width,
		Height:      videoOptions.Height,
		CreatedAt:   now,
		UpdatedAt:   now,
	}
	if err := writeOfflineVideoJob(jobDir, job); err != nil {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: err.Error()})
		return
	}

	runInput := baiduXilingOfflineVideoRunInput{
		JobID:       jobID,
		CharacterID: ch.ID,
		FigureID:    strings.TrimSpace(ch.BaiduXiling.FigureID),
		TemplateID:  templateID,
		InputType:   inputType,
		Text:        text,
		Title:       title,
		OutputPath:  filepath.Join(jobDir, baiduXilingOfflineOutputFilename(videoOptions.Transparent)),
		Width:       videoOptions.Width,
		Height:      videoOptions.Height,
		BaiduVideoInput: baiduXilingAdvancedVideoSubmitInput{
			FigureID:           strings.TrimSpace(ch.BaiduXiling.FigureID),
			TemplateID:         templateID,
			DriveType:          driveType,
			InputAudioURL:      inputAudioURL,
			Text:               text,
			Title:              title,
			Width:              videoOptions.Width,
			Height:             videoOptions.Height,
			Model:              strings.TrimSpace(os.Getenv("BAIDU_XILING_OFFLINE_MODEL")),
			TTSPerson:          videoOptions.TTSPerson,
			TTSLan:             videoOptions.TTSLan,
			TTSSpeed:           videoOptions.TTSSpeed,
			TTSVolume:          videoOptions.TTSVolume,
			TTSPitch:           videoOptions.TTSPitch,
			RiskTip:            strings.TrimSpace(os.Getenv("BAIDU_XILING_OFFLINE_RISK_TIP")),
			Transparent:        videoOptions.Transparent,
			BackgroundImageURL: videoOptions.BackgroundImageURL,
			AutoAnimoji:        videoOptions.AutoAnimoji,
			CallbackURL:        videoOptions.CallbackURL,
		},
	}
	go r.runBaiduXilingOfflineVideoJob(runInput)

	writeJSON(w, http.StatusCreated, r.offlineVideoResponse(job))
}

func (r *Router) handleGetOfflineVideo(w http.ResponseWriter, req *http.Request) {
	job, jobDir, err := r.readOfflineVideoJob(req.PathValue("id"), req.PathValue("job_id"))
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, r.offlineVideoResponseWithDir(job, jobDir))
}

func (r *Router) handleUpdateOfflineVideo(w http.ResponseWriter, req *http.Request) {
	var input updateOfflineVideoRequest
	if err := json.NewDecoder(req.Body).Decode(&input); err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid request body"})
		return
	}
	title := strings.TrimSpace(input.Title)
	if title == "" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "title is required"})
		return
	}
	if len([]rune(title)) > 120 {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "title must be 120 characters or fewer"})
		return
	}

	var updated *offlineVideoJob
	if err := r.updateOfflineVideoJob(req.PathValue("id"), req.PathValue("job_id"), func(job *offlineVideoJob) {
		job.Title = title
		updated = job
	}); err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, r.offlineVideoResponse(updated))
}

func (r *Router) handleGetOfflineVideoFile(w http.ResponseWriter, req *http.Request) {
	job, jobDir, err := r.readOfflineVideoJob(req.PathValue("id"), req.PathValue("job_id"))
	if err != nil || job.VideoFilename == "" || job.Status != "completed" {
		http.NotFound(w, req)
		return
	}
	videoPath := filepath.Join(jobDir, filepath.Base(job.VideoFilename))
	if _, err := os.Stat(videoPath); err != nil {
		http.NotFound(w, req)
		return
	}
	if contentType := mime.TypeByExtension(filepath.Ext(videoPath)); contentType != "" {
		w.Header().Set("Content-Type", contentType)
	} else {
		w.Header().Set("Content-Type", "application/octet-stream")
	}
	http.ServeFile(w, req, videoPath)
}

func (r *Router) handleDeleteOfflineVideo(w http.ResponseWriter, req *http.Request) {
	job, jobDir, err := r.readOfflineVideoJob(req.PathValue("id"), req.PathValue("job_id"))
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	if job.Status == "queued" || job.Status == "running" {
		writeJSON(w, http.StatusConflict, ErrorResponse{Error: "cannot delete an active offline video job"})
		return
	}
	if err := os.RemoveAll(jobDir); err != nil {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: err.Error()})
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (r *Router) runBaiduXilingOfflineVideoJob(in baiduXilingOfflineVideoRunInput) {
	update := func(stage string, progress int, message string) {
		_ = r.updateOfflineVideoJob(in.CharacterID, in.JobID, func(job *offlineVideoJob) {
			job.Status = "running"
			job.Stage = stage
			job.Progress = progress
			job.Message = message
		})
	}
	fail := func(stage string, err error) {
		_ = r.updateOfflineVideoJob(in.CharacterID, in.JobID, func(job *offlineVideoJob) {
			job.Status = "failed"
			job.Stage = stage
			job.Message = "Baidu Xiling offline video generation failed"
			job.Error = err.Error()
			job.FinishedAt = time.Now().UTC().Format(time.RFC3339)
		})
	}

	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Minute)
	defer cancel()

	client := baiduXilingAdvancedVideoClient{
		APIBase: strings.TrimSpace(os.Getenv("BAIDU_XILING_API_BASE")),
		AppID:   strings.TrimSpace(os.Getenv("BAIDU_XILING_APP_ID")),
		AppKey:  strings.TrimSpace(os.Getenv("BAIDU_XILING_APP_KEY")),
	}
	update("submit", 28, "Submitting Baidu Xiling synthesis task")
	submission, err := client.submit(ctx, in.BaiduVideoInput)
	if err != nil {
		fail("submit", err)
		return
	}
	_ = r.updateOfflineVideoJob(in.CharacterID, in.JobID, func(job *offlineVideoJob) {
		job.BaiduTaskID = submission.TaskID
		job.Message = "Baidu Xiling task submitted"
		job.Progress = 35
	})

	var task baiduXilingAdvancedVideoTask
	pollCount := 0
	for {
		task, err = client.queryTask(ctx, submission.TaskID, submission.Advanced)
		if err != nil {
			fail("polling", err)
			return
		}
		switch strings.ToUpper(task.Status) {
		case "SUCCESS":
			if task.VideoURL == "" {
				fail("download", errors.New("Baidu Xiling task completed without videoUrl"))
				return
			}
			update("download", 92, "Downloading Baidu Xiling video")
			if err := downloadOfflineVideo(ctx, task.VideoURL, in.OutputPath); err != nil {
				fail("download", err)
				return
			}
			_ = r.updateOfflineVideoJob(in.CharacterID, in.JobID, func(job *offlineVideoJob) {
				job.Status = "completed"
				job.Stage = "completed"
				job.Message = "Offline video is ready"
				job.Progress = 100
				job.VideoFilename = filepath.Base(in.OutputPath)
				job.RemoteVideoURL = task.VideoURL
				job.DurationMS = task.DurationMS
				job.Width = in.Width
				job.Height = in.Height
				job.FinishedAt = time.Now().UTC().Format(time.RFC3339)
			})
			return
		case "FAILED":
			message := task.FailedMessage
			if message == "" {
				message = fmt.Sprintf("Baidu Xiling task failed with code %d", task.FailedCode)
			}
			fail("failed", errors.New(message))
			return
		default:
			pollCount++
			progress := minInt(88, 35+pollCount*3)
			update("polling", progress, "Waiting for Baidu Xiling synthesis")
		}

		timer := time.NewTimer(5 * time.Second)
		select {
		case <-ctx.Done():
			timer.Stop()
			fail("timeout", ctx.Err())
			return
		case <-timer.C:
		}
	}
}

// parsePositiveInt parses a positive integer with a fallback and an upper
// bound (moved here from the deleted tasks.go).
func parsePositiveInt(value string, fallback, max int) int {
	value = strings.TrimSpace(value)
	if value == "" {
		return fallback
	}
	n, err := strconv.Atoi(value)
	if err != nil || n <= 0 {
		return fallback
	}
	if max > 0 && n > max {
		return max
	}
	return n
}

func (r *Router) offlineVideoRoot(characterID string) (string, error) {
	if r.charStore == nil {
		return "", errors.New("character store is disabled")
	}
	dir := r.charStore.CharDir(characterID)
	if dir == "" {
		return "", fmt.Errorf("character not found: %s", characterID)
	}
	root := filepath.Join(dir, offlineVideoRootName)
	if err := os.MkdirAll(root, 0755); err != nil {
		return "", err
	}
	return root, nil
}

func baiduXilingOfflineTemplateID() string {
	if value := strings.TrimSpace(os.Getenv("BAIDU_XILING_OFFLINE_TEMPLATE_ID")); value != "" {
		return value
	}
	return strings.TrimSpace(os.Getenv("BAIDU_XILING_TEMPLATE_ID"))
}

func baiduXilingOfflineResolution(ch *character.Character) (int, int) {
	width := parsePositiveInt(os.Getenv("BAIDU_XILING_OFFLINE_WIDTH"), 0, 1920)
	height := parsePositiveInt(os.Getenv("BAIDU_XILING_OFFLINE_HEIGHT"), 0, 1920)
	if width > 0 && height > 0 {
		return width, height
	}
	if ch != nil && ch.BaiduXiling != nil && ch.BaiduXiling.Width > 0 && ch.BaiduXiling.Height > 0 {
		return ch.BaiduXiling.Width, ch.BaiduXiling.Height
	}
	return 1080, 1920
}

func baiduXilingOfflineVideoOptionsFromRequest(req *http.Request, ch *character.Character) baiduXilingOfflineVideoOptions {
	defaultWidth, defaultHeight := baiduXilingOfflineResolution(ch)
	width := parsePositiveInt(strings.TrimSpace(req.FormValue("width")), defaultWidth, 3840)
	height := parsePositiveInt(strings.TrimSpace(req.FormValue("height")), defaultHeight, 3840)
	transparentDefault := parseOfflineVideoBool(os.Getenv("BAIDU_XILING_OFFLINE_TRANSPARENT"), true)
	options := baiduXilingOfflineVideoOptions{
		Width:              width,
		Height:             height,
		Transparent:        parseOfflineVideoBool(req.FormValue("transparent"), transparentDefault),
		TTSPerson:          defaultString(defaultString(req.FormValue("tts_person"), os.Getenv("BAIDU_XILING_OFFLINE_TTS_PERSON")), defaultBaiduXilingOfflineTTSPerson),
		TTSLan:             defaultString(req.FormValue("tts_lan"), os.Getenv("BAIDU_XILING_OFFLINE_TTS_LAN")),
		TTSSpeed:           offlineVideoTTSNumber(req.FormValue("tts_speed"), os.Getenv("BAIDU_XILING_OFFLINE_TTS_SPEED")),
		TTSVolume:          offlineVideoTTSNumber(req.FormValue("tts_volume"), os.Getenv("BAIDU_XILING_OFFLINE_TTS_VOLUME")),
		TTSPitch:           offlineVideoTTSNumber(req.FormValue("tts_pitch"), os.Getenv("BAIDU_XILING_OFFLINE_TTS_PITCH")),
		BackgroundImageURL: defaultString(defaultString(req.FormValue("background_image_url"), os.Getenv("BAIDU_XILING_OFFLINE_BACKGROUND_IMAGE_URL")), defaultBaiduXilingOfflineBackgroundImageURL),
		AutoAnimoji: parseOfflineVideoBool(
			req.FormValue("auto_animoji"),
			parseOfflineVideoBool(os.Getenv("BAIDU_XILING_OFFLINE_AUTO_ANIMOJI"), false),
		),
		CallbackURL: defaultString(req.FormValue("callback_url"), os.Getenv("BAIDU_XILING_OFFLINE_CALLBACK_URL")),
	}
	return options
}

func baiduXilingOfflineOutputFilename(transparent bool) string {
	if transparent {
		return "output.webm"
	}
	return "output.mp4"
}

func parseOfflineVideoBool(raw string, fallback bool) bool {
	value := strings.TrimSpace(strings.ToLower(raw))
	if value == "" {
		return fallback
	}
	switch value {
	case "1", "true", "yes", "on":
		return true
	case "0", "false", "no", "off":
		return false
	default:
		return fallback
	}
}

func offlineVideoTTSNumber(raw, envRaw string) string {
	value := strings.TrimSpace(raw)
	if value == "" {
		value = strings.TrimSpace(envRaw)
	}
	n, err := strconv.Atoi(value)
	if err != nil {
		n = 5
	}
	if n < 0 {
		n = 0
	}
	if n > 15 {
		n = 15
	}
	return strconv.Itoa(n)
}

func baiduXilingInputAudioURLFromRequest(req *http.Request) (string, error) {
	if req == nil {
		return "", errors.New("Baidu Xiling inputAudioUrl is required for VOICE driveType")
	}
	inputAudioURL := strings.TrimSpace(req.FormValue("input_audio_url"))
	if inputAudioURL == "" {
		inputAudioURL = strings.TrimSpace(req.FormValue("inputAudioUrl"))
	}
	if inputAudioURL == "" {
		return "", errors.New("Baidu Xiling inputAudioUrl is required for VOICE driveType")
	}
	parsed, err := url.Parse(inputAudioURL)
	if err != nil || parsed.Scheme == "" || parsed.Host == "" || strings.ContainsAny(inputAudioURL, " \t\r\n") {
		return "", errors.New("Baidu Xiling inputAudioUrl must be a valid absolute URL")
	}
	if parsed.Scheme != "http" && parsed.Scheme != "https" {
		return "", errors.New("Baidu Xiling inputAudioUrl must use http or https")
	}
	return inputAudioURL, nil
}

func (r *Router) readOfflineVideoJob(characterID, jobID string) (*offlineVideoJob, string, error) {
	if jobID == "" || jobID != filepath.Base(jobID) || strings.Contains(jobID, "..") {
		return nil, "", errors.New("invalid offline video job id")
	}
	root, err := r.offlineVideoRoot(characterID)
	if err != nil {
		return nil, "", err
	}
	jobDir := filepath.Join(root, jobID)
	job, err := readOfflineVideoJobFile(jobDir)
	if err != nil {
		return nil, "", err
	}
	if job.CharacterID != characterID {
		return nil, "", errors.New("offline video job does not belong to this character")
	}
	return job, jobDir, nil
}

func (r *Router) listOfflineVideoJobs(characterID string) ([]offlineVideoJobResponse, error) {
	root, err := r.offlineVideoRoot(characterID)
	if err != nil {
		return nil, err
	}
	entries, err := os.ReadDir(root)
	if err != nil {
		return nil, err
	}
	jobs := make([]offlineVideoJobResponse, 0, len(entries))
	for _, entry := range entries {
		if !entry.IsDir() {
			continue
		}
		jobDir := filepath.Join(root, entry.Name())
		job, err := readOfflineVideoJobFile(jobDir)
		if err != nil || job.CharacterID != characterID {
			continue
		}
		jobs = append(jobs, r.offlineVideoResponseWithDir(job, jobDir))
	}
	sort.Slice(jobs, func(i, j int) bool {
		return jobs[i].CreatedAt > jobs[j].CreatedAt
	})
	return jobs, nil
}

func (r *Router) updateOfflineVideoJob(characterID, jobID string, mutate func(*offlineVideoJob)) error {
	offlineVideoMu.Lock()
	defer offlineVideoMu.Unlock()
	job, jobDir, err := r.readOfflineVideoJob(characterID, jobID)
	if err != nil {
		return err
	}
	mutate(job)
	job.UpdatedAt = time.Now().UTC().Format(time.RFC3339)
	return writeOfflineVideoJob(jobDir, job)
}

func (r *Router) offlineVideoResponse(job *offlineVideoJob) offlineVideoJobResponse {
	root, err := r.offlineVideoRoot(job.CharacterID)
	if err != nil {
		return offlineVideoJobResponse{offlineVideoJob: *job}
	}
	return r.offlineVideoResponseWithDir(job, filepath.Join(root, job.ID))
}

func (r *Router) offlineVideoResponseWithDir(job *offlineVideoJob, jobDir string) offlineVideoJobResponse {
	resp := offlineVideoJobResponse{offlineVideoJob: *job}
	if job.Status == "completed" && job.VideoFilename != "" {
		if _, err := os.Stat(filepath.Join(jobDir, filepath.Base(job.VideoFilename))); err == nil {
			resp.VideoURL = fmt.Sprintf("/api/v1/characters/%s/offline-videos/%s/video", job.CharacterID, job.ID)
		}
	}
	return resp
}

func readOfflineVideoJobFile(jobDir string) (*offlineVideoJob, error) {
	data, err := os.ReadFile(filepath.Join(jobDir, "job.json"))
	if err != nil {
		return nil, err
	}
	var job offlineVideoJob
	if err := json.Unmarshal(data, &job); err != nil {
		return nil, err
	}
	return &job, nil
}

func writeOfflineVideoJob(jobDir string, job *offlineVideoJob) error {
	if err := os.MkdirAll(jobDir, 0755); err != nil {
		return err
	}
	data, err := json.MarshalIndent(job, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(filepath.Join(jobDir, "job.json"), data, 0644)
}

func defaultOfflineVideoTitle() string {
	return time.Now().Format("2006-01-02 15:04:05")
}

func downloadOfflineVideo(ctx context.Context, remoteURL, outputPath string) error {
	if strings.TrimSpace(remoteURL) == "" {
		return errors.New("remote video URL is required")
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, remoteURL, nil)
	if err != nil {
		return err
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("download offline video failed: HTTP %d", resp.StatusCode)
	}
	if err := os.MkdirAll(filepath.Dir(outputPath), 0755); err != nil {
		return err
	}
	tmpPath := outputPath + ".tmp"
	out, err := os.Create(tmpPath)
	if err != nil {
		return err
	}
	const maxVideoBytes = int64(2 << 30)
	written, copyErr := io.Copy(out, io.LimitReader(resp.Body, maxVideoBytes+1))
	closeErr := out.Close()
	if copyErr != nil {
		_ = os.Remove(tmpPath)
		return copyErr
	}
	if closeErr != nil {
		_ = os.Remove(tmpPath)
		return closeErr
	}
	if written > maxVideoBytes {
		_ = os.Remove(tmpPath)
		return errors.New("downloaded video exceeds 2GB")
	}
	return os.Rename(tmpPath, outputPath)
}

func minInt(a, b int) int {
	if a < b {
		return a
	}
	return b
}
