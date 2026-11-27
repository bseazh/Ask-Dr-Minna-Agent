import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AdminPage } from "./AdminPage";

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const safety = {
  id: "safety-1",
  kind: "safety",
  title: "Immediate danger",
  category: "crisis",
  guidance: "Contact local emergency services now.",
  when_to_use: "Immediate danger",
  limitations: "",
  created_at: "2026-08-17T00:00:00Z",
  updated_at: "2026-08-17T00:00:00Z",
};

const videos = [
  {
    id: "video-1",
    title: "A calmer bedtime",
    category: "Sleep",
    video_url: "https://example.com/bedtime.mp4",
    thumbnail_url: "",
    caption_url: "",
    summary: "A detailed approved video about bedtime struggles and evening routines.",
    transcript: "",
    when_to_use: "bedtime struggles",
    example_questions: "Why does my child fight bedtime?",
    age_range: "3-8",
    limitations: "",
    language: "en",
    duration_seconds: 180,
    active: true,
    placeholder: false,
    created_at: "2026-08-17T00:00:00Z",
    updated_at: "2026-08-17T00:00:00Z",
  },
  {
    id: "video-2",
    title: "Starting a new school",
    category: "School transitions",
    video_url: "https://example.com/school.mp4",
    thumbnail_url: "",
    caption_url: "",
    summary: "A detailed approved video about helping children enter a new school.",
    transcript: "",
    when_to_use: "new school transition",
    example_questions: "How can my child settle into a new school?",
    age_range: "5-12",
    limitations: "",
    language: "en",
    duration_seconds: 210,
    active: true,
    placeholder: true,
    created_at: "2026-08-17T00:00:00Z",
    updated_at: "2026-08-17T00:00:00Z",
  },
];

describe("AdminPage", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("shows the focused password-only access screen", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => response({ detail: "Admin login required" }, 401)));
    render(<BrowserRouter><AdminPage /></BrowserRouter>);

    expect(await screen.findByLabelText(/Management password/i)).toBeVisible();
    expect(screen.getByText(/Enter the shared password/i)).toBeVisible();
  });

  it("keeps video, safety and question counts stable while searching", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/admin/me") return response({ csrfToken: "test-csrf" });
      if (url === "/api/admin/videos?query=") return response(videos);
      if (url === "/api/admin/content?query=&kind=") return response([safety]);
      if (url === "/api/admin/unanswered-questions?status=open") return response([]);
      return response({ detail: `Unexpected request: ${url}` }, 500);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<BrowserRouter><AdminPage /></BrowserRouter>);

    expect(await screen.findByRole("button", { name: "Video library 2" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Safety responses 1" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Questions to review 0" })).toBeVisible();
    expect(screen.getByText("A calmer bedtime")).toBeVisible();

    fireEvent.change(screen.getByPlaceholderText(/Search videos/i), {
      target: { value: "school" },
    });
    expect(screen.getByText("Starting a new school")).toBeVisible();
    expect(screen.queryByText("A calmer bedtime")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Video library 2" })).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Safety responses 1" }));
    expect(screen.getByText("Immediate danger")).toBeVisible();
    expect(screen.queryByText("Starting a new school")).not.toBeInTheDocument();
  });

  it("starts a matching video from the questions workspace", async () => {
    const question = {
      id: "question-1",
      question: "How can I help my child settle into a new school?",
      occurrence_count: 3,
      status: "open",
      first_seen: "2026-08-16T08:00:00Z",
      last_seen: "2026-08-17T08:00:00Z",
    };
    const saved = videos[1];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/admin/me") return response({ csrfToken: "test-csrf" });
      if (url === "/api/admin/videos?query=") return response([]);
      if (url === "/api/admin/content?query=&kind=") return response([safety]);
      if (url === "/api/admin/unanswered-questions?status=open") return response([question]);
      if (url === "/api/admin/videos" && init?.method === "POST") return response(saved, 201);
      if (
        url === "/api/admin/unanswered-questions/question-1"
        && init?.method === "PUT"
      ) {
        return response({ ...question, status: "reviewed" });
      }
      return response({ detail: `Unexpected request: ${url}` }, 500);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<BrowserRouter><AdminPage /></BrowserRouter>);

    fireEvent.click(await screen.findByRole("button", { name: "Questions to review 1" }));
    fireEvent.click(screen.getByRole("button", { name: "Add matching video" }));
    expect(await screen.findByRole("dialog", { name: "Add approved video" })).toBeVisible();
    expect(screen.getByLabelText("Example parent questions")).toHaveValue(question.question);

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: saved.title } });
    fireEvent.change(screen.getByLabelText("Category"), { target: { value: saved.category } });
    fireEvent.change(screen.getByLabelText("Video URL"), { target: { value: saved.video_url } });
    fireEvent.change(screen.getByLabelText(/Approved summary/), { target: { value: saved.summary } });
    fireEvent.click(screen.getByRole("button", { name: "Save video" }));

    expect(await screen.findByText(`${saved.title} saved and available now.`)).toBeVisible();
    expect(screen.getByRole("button", { name: "Video library 1" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Questions to review 0" })).toBeVisible();
    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([input, init]) => (
        String(input) === "/api/admin/videos" && init?.method === "POST"
      ))).toBe(true);
    });
  });
});
