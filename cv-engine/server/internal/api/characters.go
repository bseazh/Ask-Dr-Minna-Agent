package api

import (
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"

	"github.com/cyberverse/server/internal/character"
)

type updateOfflineVideoTTSRequest struct {
	Provider string `json:"provider"`
	Model    string `json:"model"`
	Voice    string `json:"voice"`
}

func (r *Router) handleListCharacters(w http.ResponseWriter, req *http.Request) {
	writeJSON(w, http.StatusOK, r.charStore.List())
}

func (r *Router) handleGetCharacter(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	c, err := r.charStore.Get(id)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (r *Router) handleCreateCharacter(w http.ResponseWriter, req *http.Request) {
	var c character.Character
	if err := json.NewDecoder(req.Body).Decode(&c); err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid JSON: " + err.Error()})
		return
	}
	if c.Name == "" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "name is required"})
		return
	}

	created, err := r.charStore.Create(&c)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: err.Error()})
		return
	}
	writeJSON(w, http.StatusCreated, created)
}

func (r *Router) handleUpdateCharacter(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	var c character.Character
	if err := json.NewDecoder(req.Body).Decode(&c); err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid JSON: " + err.Error()})
		return
	}

	updated, err := r.charStore.Update(id, &c)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, updated)
}

func (r *Router) handleUpdateCharacterOfflineVideoTTS(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	var body updateOfflineVideoTTSRequest
	if err := json.NewDecoder(req.Body).Decode(&body); err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid JSON: " + err.Error()})
		return
	}
	provider := strings.TrimSpace(body.Provider)
	if provider == "" {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "provider is required"})
		return
	}
	if !r.configuredTTSProvider(provider) {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "unsupported tts provider: " + provider})
		return
	}
	updated, err := r.charStore.UpdateOfflineVideoTTS(id, &character.OfflineVideoTTS{
		Provider: provider,
		Model:    strings.TrimSpace(body.Model),
		Voice:    strings.TrimSpace(body.Voice),
	})
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, updated)
}

func (r *Router) handleDeleteCharacter(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	if err := r.charStore.Delete(id); err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// handleUploadAvatar uploads an image to the character's images/ directory.
// Kept at POST /api/v1/characters/{id}/avatar for frontend compatibility.
func (r *Router) handleUploadAvatar(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	if _, err := r.charStore.Get(id); err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}

	if err := req.ParseMultipartForm(10 << 20); err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "file too large"})
		return
	}

	file, handler, err := req.FormFile("avatar")
	if err != nil {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "avatar file required"})
		return
	}
	defer file.Close()

	ext := filepath.Ext(handler.Filename)
	if ext == "" {
		ext = ".png"
	}

	imgDir := r.charStore.ImagesDir(id)
	if imgDir == "" {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: "character directory not found"})
		return
	}
	if err := os.MkdirAll(imgDir, 0755); err != nil {
		log.Printf("Failed to create images dir: %v", err)
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: "server error"})
		return
	}

	baseName := r.charStore.NextImageFilename(id)
	filename := baseName + ext
	destPath := filepath.Join(imgDir, filename)

	dest, err := os.Create(destPath)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: "failed to save file"})
		return
	}
	defer dest.Close()

	if _, err := io.Copy(dest, file); err != nil {
		writeJSON(w, http.StatusInternalServerError, ErrorResponse{Error: "failed to write file"})
		return
	}

	// Add image to character's image list
	info := character.ImageInfo{
		Filename: filename,
		OrigName: handler.Filename,
		AddedAt:  fmt.Sprintf("%d", handler.Size),
	}
	if err := r.charStore.AddImage(id, info); err != nil {
		log.Printf("Failed to add image record: %v", err)
	}

	c, _ := r.charStore.Get(id)
	writeJSON(w, http.StatusOK, map[string]string{
		"path":     c.AvatarImage,
		"filename": filename,
	})
}

// handleListImages returns all images for a character.
func (r *Router) handleListImages(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	imgs, err := r.charStore.ListImages(id)
	if err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}

	// Add URL field for each image
	type imageResp struct {
		character.ImageInfo
		URL string `json:"url"`
	}
	result := make([]imageResp, len(imgs))
	for i, img := range imgs {
		result[i] = imageResp{
			ImageInfo: img,
			URL:       fmt.Sprintf("/api/v1/characters/%s/images/%s", id, img.Filename),
		}
	}
	writeJSON(w, http.StatusOK, result)
}

// handleGetCharacterImage serves an image file from the character's images/ directory.
func (r *Router) handleGetCharacterImage(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	filename := req.PathValue("filename")

	if filename == "" || filename != filepath.Base(filename) || strings.Contains(filename, "..") {
		http.NotFound(w, req)
		return
	}

	imgDir := r.charStore.ImagesDir(id)
	if imgDir == "" {
		http.NotFound(w, req)
		return
	}

	imgPath := filepath.Join(imgDir, filename)
	if _, err := os.Stat(imgPath); err != nil {
		http.NotFound(w, req)
		return
	}

	http.ServeFile(w, req, imgPath)
}

// handleDeleteImage removes an image from a character.
func (r *Router) handleDeleteImage(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	filename := req.PathValue("filename")

	if filename == "" || filename != filepath.Base(filename) || strings.Contains(filename, "..") {
		writeJSON(w, http.StatusBadRequest, ErrorResponse{Error: "invalid filename"})
		return
	}

	// Delete file from disk
	imgDir := r.charStore.ImagesDir(id)
	if imgDir == "" {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: "character not found"})
		return
	}
	imgPath := filepath.Join(imgDir, filename)
	os.Remove(imgPath)

	// Remove from character record
	if err := r.charStore.RemoveImage(id, filename); err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}

	w.WriteHeader(http.StatusNoContent)
}

// handleActivateImage sets a specific image as the character's active avatar.
func (r *Router) handleActivateImage(w http.ResponseWriter, req *http.Request) {
	id := req.PathValue("id")
	filename := req.PathValue("filename")

	if err := r.charStore.ActivateImage(id, filename); err != nil {
		writeJSON(w, http.StatusNotFound, ErrorResponse{Error: err.Error()})
		return
	}

	c, _ := r.charStore.Get(id)
	writeJSON(w, http.StatusOK, map[string]any{
		"active_image": c.ActiveImage,
		"avatar_image": c.AvatarImage,
	})
}

// handleGetAvatar serves avatar files (backward compatibility for old /api/v1/avatars/{filename} URLs).
func (r *Router) handleGetAvatar(w http.ResponseWriter, req *http.Request) {
	filename := req.PathValue("filename")
	if filename == "" || filename != filepath.Base(filename) || strings.Contains(filename, "..") {
		http.NotFound(w, req)
		return
	}

	// Legacy path: look in old data/avatars/ directory
	avatarPath := filepath.Join(filepath.Dir(r.charStore.BaseDir()), "avatars", filename)
	if _, err := os.Stat(avatarPath); err != nil {
		http.NotFound(w, req)
		return
	}

	http.ServeFile(w, req, avatarPath)
}
