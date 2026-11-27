import { useMemo } from "react";

import type { UnansweredQuestion } from "../lib/types";
import { SearchIcon } from "./Icons";

function formatDateTime(value: string) {
  return new Intl.DateTimeFormat("en", {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(value));
}

interface QuestionReviewWorkspaceProps {
  questions: UnansweredQuestion[];
  loading: boolean;
  query: string;
  onQueryChange: (value: string) => void;
  onReviewed: (question: UnansweredQuestion) => void;
  onCreateVideo: (question: UnansweredQuestion) => void;
}

export function QuestionReviewWorkspace({
  questions,
  loading,
  query,
  onQueryChange,
  onReviewed,
  onCreateVideo,
}: QuestionReviewWorkspaceProps) {
  const visibleQuestions = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase();
    return questions.filter((item) => (
      !normalizedQuery || item.question.toLocaleLowerCase().includes(normalizedQuery)
    ));
  }, [query, questions]);

  return (
    <>
      <header className="studio-header question-review-header">
        <div>
          <p className="eyebrow">Coverage gaps</p>
          <h1>Questions to review</h1>
          <p>Add a Dr. Minna video for recurring questions or mark a question as reviewed.</p>
        </div>
      </header>

      <div className="studio-toolbar">
        <label className="search-field">
          <SearchIcon />
          <span className="sr-only">Search questions</span>
          <input
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            placeholder="Search parent questions"
          />
        </label>
        <span>{loading ? "Updating…" : `${visibleQuestions.length} open`}</span>
      </div>

      <section className="question-review-list" aria-live="polite">
        {!loading && visibleQuestions.length === 0 && (
          <div className="empty-content question-review-empty">
            <span>✓</span>
            <h2>{query ? "No matching questions" : "No questions waiting"}</h2>
            <p>
              {query
                ? "Clear the search to see all open questions."
                : "Questions without a sufficiently relevant video will appear here."}
            </p>
          </div>
        )}
        {visibleQuestions.map((item) => (
          <article className="question-review-row" key={item.id}>
            <div
              className="question-frequency"
              aria-label={`Asked ${item.occurrence_count} ${item.occurrence_count === 1 ? "time" : "times"}`}
            >
              <strong>{item.occurrence_count}</strong>
              <span>{item.occurrence_count === 1 ? "ask" : "asks"}</span>
            </div>
            <div className="unanswered-question">
              <p>{item.question}</p>
              <small>
                First seen {formatDateTime(item.first_seen)} · Latest {formatDateTime(item.last_seen)}
              </small>
            </div>
            <div className="unanswered-actions">
              <button className="button ghost compact" onClick={() => onReviewed(item)}>
                Mark reviewed
              </button>
              <button className="button primary compact" onClick={() => onCreateVideo(item)}>
                Add matching video
              </button>
            </div>
          </article>
        ))}
      </section>
    </>
  );
}
