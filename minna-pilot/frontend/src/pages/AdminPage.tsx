import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { CheckIcon, LockIcon, PlusIcon, SearchIcon } from "../components/Icons";
import { QuestionReviewWorkspace } from "../components/QuestionReviewWorkspace";
import { ApiError, api } from "../lib/api";
import type {
  ContentDraft,
  ContentItem,
  UnansweredQuestion,
  VideoDraft,
  VideoItem,
} from "../lib/types";

type Workspace = "videos" | "safety" | "questions";

const emptySafetyDraft: ContentDraft = {
  kind: "safety",
  title: "",
  category: "",
  guidance: "",
  when_to_use: "",
  limitations: "",
};

const emptyVideoDraft: VideoDraft = {
  id: null,
  title: "",
  category: "",
  video_url: "",
  thumbnail_url: "",
  caption_url: "",
  summary: "",
  transcript: "",
  when_to_use: "",
  example_questions: "",
  age_range: "",
  limitations: "",
  language: "en",
  duration_seconds: null,
  active: true,
  placeholder: false,
};

function formatDate(value: string) {
  return new Intl.DateTimeFormat("en", {
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(new Date(value));
}

function LoginView({ onLogin }: { onLogin: (csrf: string) => void }) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await api.adminLogin(password);
      onLogin(result.csrfToken);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The password could not be checked.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="admin-login-shell">
      <section className="admin-login-card">
        <a className="admin-wordmark" href="/"><strong>Content studio</strong></a>
        <div className="login-intro">
          <h1>Manage approved videos.</h1>
          <p>Enter the shared password to continue.</p>
        </div>
        <form onSubmit={submit}>
          <input
            className="sr-only"
            name="username"
            value="content-admin"
            autoComplete="username"
            readOnly
            tabIndex={-1}
            aria-hidden="true"
          />
          <label htmlFor="admin-password">Management password</label>
          <div className="password-field">
            <LockIcon />
            <input
              id="admin-password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              autoFocus
            />
          </div>
          {error && <div className="error-banner">{error}</div>}
          <button className="button primary wide" disabled={busy || !password}>
            {busy ? "Checking…" : "Continue"}
          </button>
        </form>
      </section>
    </main>
  );
}

interface SafetyEditorProps {
  item: ContentItem | null;
  csrfToken: string;
  onClose: () => void;
  onSaved: (item: ContentItem) => void;
}

function SafetyEditor({ item, csrfToken, onClose, onSaved }: SafetyEditorProps) {
  const [draft, setDraft] = useState<ContentDraft>(item ? {
    kind: "safety",
    title: item.title,
    category: item.category,
    guidance: item.guidance,
    when_to_use: item.when_to_use,
    limitations: item.limitations,
  } : emptySafetyDraft);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const field = (name: keyof ContentDraft, value: string) =>
    setDraft((current) => ({ ...current, [name]: value }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const saved = item
        ? await api.updateContent(item.id, draft, csrfToken)
        : await api.createContent(draft, csrfToken);
      onSaved(saved);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The safety response could not be saved.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="editor-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="content-editor"
        role="dialog"
        aria-modal="true"
        aria-labelledby="safety-editor-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <div>
            <p className="eyebrow">{item ? "Edit response" : "Add response"}</p>
            <h2 id="safety-editor-title">{item?.title ?? "Add fixed safety response"}</h2>
          </div>
          <button className="close-editor" onClick={onClose} aria-label="Close editor">×</button>
        </header>
        <form onSubmit={submit}>
          <div className="field-row two-columns">
            <label>
              Title
              <input value={draft.title} onChange={(event) => field("title", event.target.value)} required />
            </label>
            <label>
              Risk category
              <input value={draft.category} onChange={(event) => field("category", event.target.value)} required />
            </label>
          </div>
          <label>
            Approved fixed response
            <textarea value={draft.guidance} onChange={(event) => field("guidance", event.target.value)} rows={6} required />
          </label>
          <label>
            When to use
            <textarea value={draft.when_to_use} onChange={(event) => field("when_to_use", event.target.value)} rows={3} />
          </label>
          <label>
            Limitations
            <textarea value={draft.limitations} onChange={(event) => field("limitations", event.target.value)} rows={3} />
          </label>
          {error && <div className="error-banner">{error}</div>}
          <footer>
            <div>
              <button type="button" className="button secondary" onClick={onClose}>Cancel</button>
              <button className="button primary" disabled={busy}>
                <CheckIcon /> {busy ? "Saving…" : "Save response"}
              </button>
            </div>
          </footer>
        </form>
      </section>
    </div>
  );
}

interface VideoEditorProps {
  item: VideoItem | null;
  sourceQuestion?: UnansweredQuestion | null;
  csrfToken: string;
  onClose: () => void;
  onSaved: (item: VideoItem) => void;
}

function VideoEditor({
  item,
  sourceQuestion,
  csrfToken,
  onClose,
  onSaved,
}: VideoEditorProps) {
  const [draft, setDraft] = useState<VideoDraft>(item ? {
    id: item.id,
    title: item.title,
    category: item.category,
    video_url: item.video_url,
    thumbnail_url: item.thumbnail_url,
    caption_url: item.caption_url,
    summary: item.summary,
    transcript: item.transcript,
    when_to_use: item.when_to_use,
    example_questions: item.example_questions,
    age_range: item.age_range,
    limitations: item.limitations,
    language: item.language,
    duration_seconds: item.duration_seconds,
    active: item.active,
    placeholder: item.placeholder,
  } : {
    ...emptyVideoDraft,
    example_questions: sourceQuestion?.question ?? "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const textField = (name: keyof VideoDraft, value: string) =>
    setDraft((current) => ({ ...current, [name]: value }));
  const flagField = (name: "active" | "placeholder", value: boolean) =>
    setDraft((current) => ({ ...current, [name]: value }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const saved = item
        ? await api.updateVideo(item.id, draft, csrfToken)
        : await api.createVideo(draft, csrfToken);
      onSaved(saved);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The video could not be saved.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="editor-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="content-editor video-editor"
        role="dialog"
        aria-modal="true"
        aria-labelledby="video-editor-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <div>
            <p className="eyebrow">{item ? "Edit video" : "Add video"}</p>
            <h2 id="video-editor-title">{item?.title ?? "Add approved video"}</h2>
          </div>
          <button className="close-editor" onClick={onClose} aria-label="Close editor">×</button>
        </header>
        {sourceQuestion && <blockquote className="source-question">{sourceQuestion.question}</blockquote>}
        <form onSubmit={submit}>
          <div className="field-row two-columns">
            <label>
              Title
              <input value={draft.title} onChange={(event) => textField("title", event.target.value)} required />
            </label>
            <label>
              Category
              <input value={draft.category} onChange={(event) => textField("category", event.target.value)} required />
            </label>
          </div>
          <label>
            Video URL
            <input type="url" value={draft.video_url} onChange={(event) => textField("video_url", event.target.value)} required />
          </label>
          <label>
            Approved summary
            <textarea value={draft.summary} onChange={(event) => textField("summary", event.target.value)} rows={5} required />
            <small>Explain what the video covers in enough detail for reliable matching.</small>
          </label>
          <label>
            Example parent questions
            <textarea value={draft.example_questions} onChange={(event) => textField("example_questions", event.target.value)} rows={3} />
          </label>
          <label>
            When to use
            <textarea value={draft.when_to_use} onChange={(event) => textField("when_to_use", event.target.value)} rows={3} />
          </label>
          <label>
            Approved transcript
            <textarea value={draft.transcript} onChange={(event) => textField("transcript", event.target.value)} rows={7} />
          </label>
          <div className="field-row two-columns">
            <label>
              Age range
              <input value={draft.age_range} onChange={(event) => textField("age_range", event.target.value)} placeholder="For example: 3–8" />
            </label>
            <label>
              Duration in seconds
              <input
                type="number"
                min="1"
                value={draft.duration_seconds ?? ""}
                onChange={(event) => setDraft((current) => ({
                  ...current,
                  duration_seconds: event.target.value ? Number(event.target.value) : null,
                }))}
              />
            </label>
          </div>
          <label>
            Thumbnail URL
            <input type="url" value={draft.thumbnail_url} onChange={(event) => textField("thumbnail_url", event.target.value)} />
          </label>
          <label>
            WebVTT caption URL
            <input type="url" value={draft.caption_url} onChange={(event) => textField("caption_url", event.target.value)} />
          </label>
          <label>
            Limitations
            <textarea value={draft.limitations} onChange={(event) => textField("limitations", event.target.value)} rows={3} />
          </label>
          <div className="video-flags">
            <label>
              <input type="checkbox" checked={draft.active} onChange={(event) => flagField("active", event.target.checked)} />
              Active for recommendations
            </label>
            <label>
              <input type="checkbox" checked={draft.placeholder} onChange={(event) => flagField("placeholder", event.target.checked)} />
              Placeholder content
            </label>
          </div>
          {error && <div className="error-banner">{error}</div>}
          <footer>
            <div>
              <button type="button" className="button secondary" onClick={onClose}>Cancel</button>
              <button className="button primary" disabled={busy}>
                <CheckIcon /> {busy ? "Saving…" : "Save video"}
              </button>
            </div>
          </footer>
        </form>
      </section>
    </div>
  );
}

export function AdminPage() {
  const [authState, setAuthState] = useState<"checking" | "signed-out" | "signed-in">("checking");
  const [csrfToken, setCsrfToken] = useState("");
  const [workspace, setWorkspace] = useState<Workspace>("videos");
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [safetyItems, setSafetyItems] = useState<ContentItem[]>([]);
  const [unanswered, setUnanswered] = useState<UnansweredQuestion[]>([]);
  const [query, setQuery] = useState("");
  const [questionQuery, setQuestionQuery] = useState("");
  const [editingVideo, setEditingVideo] = useState<VideoItem | "new" | null>(null);
  const [sourceQuestion, setSourceQuestion] = useState<UnansweredQuestion | null>(null);
  const [editingSafety, setEditingSafety] = useState<ContentItem | "new" | null>(null);
  const [loading, setLoading] = useState(false);
  const [questionsLoading, setQuestionsLoading] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");

  useEffect(() => {
    api.adminMe()
      .then((result) => {
        setCsrfToken(result.csrfToken);
        setAuthState("signed-in");
      })
      .catch(() => setAuthState("signed-out"));
  }, []);

  const loadLibrary = useCallback(async () => {
    if (authState !== "signed-in") return;
    setLoading(true);
    setError("");
    try {
      const [videoItems, contentItems] = await Promise.all([
        api.listVideos(),
        api.listContent(),
      ]);
      setVideos(videoItems);
      setSafetyItems(contentItems.filter((item) => item.kind === "safety"));
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setAuthState("signed-out");
      } else {
        setError(caught instanceof Error ? caught.message : "The library could not be loaded.");
      }
    } finally {
      setLoading(false);
    }
  }, [authState]);

  const loadQuestions = useCallback(async () => {
    if (authState !== "signed-in") return;
    setQuestionsLoading(true);
    try {
      setUnanswered(await api.listUnansweredQuestions());
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setAuthState("signed-out");
      } else {
        setError(caught instanceof Error ? caught.message : "Questions could not be loaded.");
      }
    } finally {
      setQuestionsLoading(false);
    }
  }, [authState]);

  useEffect(() => {
    void loadLibrary();
    void loadQuestions();
  }, [loadLibrary, loadQuestions]);

  const visibleVideos = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    return videos.filter((item) => (
      !normalized || [item.title, item.category, item.summary]
        .some((value) => value.toLocaleLowerCase().includes(normalized))
    ));
  }, [query, videos]);

  const visibleSafety = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    return safetyItems.filter((item) => (
      !normalized || [item.title, item.category, item.guidance]
        .some((value) => value.toLocaleLowerCase().includes(normalized))
    ));
  }, [query, safetyItems]);

  const showToast = (message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(""), 3500);
  };

  const markQuestionReviewed = async (item: UnansweredQuestion) => {
    try {
      await api.updateUnansweredQuestion(item.id, "reviewed", csrfToken);
      setUnanswered((current) => current.filter((question) => question.id !== item.id));
      showToast("Question marked reviewed.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The question could not be updated.");
    }
  };

  if (authState === "checking") {
    return <div className="admin-loading"><span className="connection-spinner" /> Checking access…</div>;
  }
  if (authState === "signed-out") {
    return <LoginView onLogin={(csrf) => { setCsrfToken(csrf); setAuthState("signed-in"); }} />;
  }

  return (
    <div className="admin-shell">
      <aside className="admin-sidebar">
        <a className="admin-wordmark" href={`${import.meta.env.BASE_URL}admin`}><strong>Content studio</strong></a>
        <nav aria-label="Content studio sections">
          <button className={workspace === "videos" ? "active" : ""} onClick={() => { setWorkspace("videos"); setQuery(""); }}>
            Video library <span>{videos.length}</span>
          </button>
          <button className={workspace === "safety" ? "active" : ""} onClick={() => { setWorkspace("safety"); setQuery(""); }}>
            Safety responses <span>{safetyItems.length}</span>
          </button>
          <button className={workspace === "questions" ? "active questions-nav" : "questions-nav"} onClick={() => setWorkspace("questions")}>
            Questions to review <span>{unanswered.length}</span>
          </button>
        </nav>
        <button
          className="sidebar-logout"
          onClick={async () => {
            await api.adminLogout(csrfToken).catch(() => undefined);
            setAuthState("signed-out");
          }}
        >
          Sign out
        </button>
      </aside>

      <main className="content-studio">
        {error && <div className="error-banner">{error}</div>}
        {toast && <div className="save-toast"><CheckIcon /> {toast}</div>}

        {workspace === "questions" ? (
          <QuestionReviewWorkspace
            questions={unanswered}
            loading={questionsLoading}
            query={questionQuery}
            onQueryChange={setQuestionQuery}
            onReviewed={(question) => void markQuestionReviewed(question)}
            onCreateVideo={(question) => {
              setSourceQuestion(question);
              setEditingVideo("new");
            }}
          />
        ) : (
          <>
            <header className="studio-header">
              <div>
                <p className="eyebrow">{workspace === "videos" ? "Approved viewing" : "Fixed responses"}</p>
                <h1>{workspace === "videos" ? "Video library" : "Safety responses"}</h1>
              </div>
              <button
                className="button primary"
                onClick={() => workspace === "videos" ? setEditingVideo("new") : setEditingSafety("new")}
              >
                <PlusIcon /> {workspace === "videos" ? "Add video" : "Add response"}
              </button>
            </header>

            <div className="studio-toolbar">
              <label className="search-field">
                <SearchIcon />
                <span className="sr-only">Search library</span>
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder={workspace === "videos" ? "Search videos, categories or summaries" : "Search safety responses"}
                />
              </label>
              <span>
                {loading
                  ? "Updating…"
                  : `${workspace === "videos" ? visibleVideos.length : visibleSafety.length} items`}
              </span>
            </div>

            <section className="content-list" aria-live="polite">
              {!loading && workspace === "videos" && visibleVideos.length === 0 && (
                <div className="empty-content">
                  <span>＋</span>
                  <h2>No videos yet</h2>
                  <p>Add the first approved video or wait for the Google Sheet import.</p>
                </div>
              )}
              {workspace === "videos" && visibleVideos.map((item) => (
                <article key={item.id} className="content-row video-row">
                  <span className={`content-kind ${item.active ? "guidance" : "inactive"}`}>
                    {item.active ? "Active" : "Inactive"}
                  </span>
                  <div>
                    <h2>{item.title}</h2>
                    <p>{item.summary}</p>
                    {item.placeholder && <small className="placeholder-label">Placeholder</small>}
                  </div>
                  <div className="content-meta">
                    <span>{item.category}</span>
                    <small>Updated {formatDate(item.updated_at)}</small>
                  </div>
                  <button className="button secondary compact" onClick={() => setEditingVideo(item)}>Edit</button>
                </article>
              ))}

              {!loading && workspace === "safety" && visibleSafety.length === 0 && (
                <div className="empty-content">
                  <span>＋</span>
                  <h2>No safety responses</h2>
                  <p>Add a fixed approved response before public testing.</p>
                </div>
              )}
              {workspace === "safety" && visibleSafety.map((item) => (
                <article key={item.id} className="content-row">
                  <span className="content-kind safety">Safety</span>
                  <div><h2>{item.title}</h2><p>{item.guidance}</p></div>
                  <div className="content-meta"><span>{item.category}</span><small>Updated {formatDate(item.updated_at)}</small></div>
                  <button className="button secondary compact" onClick={() => setEditingSafety(item)}>Edit</button>
                </article>
              ))}
            </section>
          </>
        )}
      </main>

      {editingVideo && (
        <VideoEditor
          item={editingVideo === "new" ? null : editingVideo}
          sourceQuestion={sourceQuestion}
          csrfToken={csrfToken}
          onClose={() => {
            setEditingVideo(null);
            setSourceQuestion(null);
          }}
          onSaved={async (saved) => {
            setEditingVideo(null);
            setVideos((current) => [saved, ...current.filter((item) => item.id !== saved.id)]);
            if (sourceQuestion) await markQuestionReviewed(sourceQuestion);
            setSourceQuestion(null);
            showToast(`${saved.title} saved and available now.`);
          }}
        />
      )}

      {editingSafety && (
        <SafetyEditor
          item={editingSafety === "new" ? null : editingSafety}
          csrfToken={csrfToken}
          onClose={() => setEditingSafety(null)}
          onSaved={(saved) => {
            setEditingSafety(null);
            setSafetyItems((current) => [saved, ...current.filter((item) => item.id !== saved.id)]);
            showToast(`${saved.title} saved.`);
          }}
        />
      )}
    </div>
  );
}
