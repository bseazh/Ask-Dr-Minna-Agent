import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ConversationPage } from "./ConversationPage";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ConversationPage", () => {
  beforeEach(() => {
    let turn = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const path = String(input);
        if (path === "/api/runtime") {
          return jsonResponse({
            avatarMode: "mock",
            requestedMode: "mock",
            liveReady: false,
            missingConfiguration: [],
            llmMode: "mock",
            conversationTextRecorded: false,
          });
        }
        if (path === "/api/sessions") {
          return jsonResponse({
            sessionId: "mock-session",
            mode: "mock",
            roundEndsAt: new Date(Date.now() + 300_000).toISOString(),
            roundDurationSeconds: 300,
          });
        }
        if (path === "/api/rounds/respond") {
          turn += 1;
          return jsonResponse({
            response:
              turn === 1
                ? "Thank you for sharing that. What part feels most difficult right now?"
                : "I have enough context to find one approved video.",
            readyForRecommendation: turn > 1,
            risk: null,
            ignored: false,
            secondsRemaining: 280,
          });
        }
        if (path === "/api/rounds/recommend") {
          return jsonResponse({
            matched: true,
            handoffText:
              "Thank you for sharing what has been happening. I have enough context, and I found " +
              "a Dr. Minna video that focuses on sleep and routines. This video may help you.",
            completionReason: "context_ready",
            video: {
              id: "bedtime-video",
              title: "A calmer bedtime",
              category: "Sleep and routines",
              videoUrl: "https://example.com/bedtime.mp4",
              thumbnailUrl: "",
              captionUrl: "",
              durationSeconds: 180,
            },
          });
        }
        if (path === "/api/rounds/continue-text") {
          return jsonResponse({
            response:
              "Welcome back. What stood out to you, or what would you like to clarify?",
          });
        }
        if (path === "/api/rounds/follow-up") {
          return jsonResponse({
            response:
              "The selected video focuses on calm and predictable bedtime routines.",
            risk: null,
            ignored: false,
            sources: ["bedtime-video"],
          });
        }
        if (path.includes("/api/sessions/mock-session")) {
          return new Response(null, { status: 204 });
        }
        return jsonResponse({ detail: "Not found" }, 404);
      }),
    );
  });

  afterEach(() => vi.unstubAllGlobals());

  it("uses text fallback, recommends one video, then keeps the same session for follow-up", async () => {
    render(
      <BrowserRouter>
        <ConversationPage />
      </BrowserRouter>,
    );
    expect(
      screen.queryByText(/mock|anam|provider|rag/i),
    ).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: /Start voice conversation/i }),
    );
    let composer = await screen.findByLabelText(/Type instead/i);
    fireEvent.change(composer, {
      target: { value: "Bedtime becomes a battle." },
    });
    fireEvent.click(screen.getByRole("button", { name: /Send message/i }));
    expect(
      await screen.findAllByText(/What part feels most difficult/i),
    ).not.toHaveLength(0);

    composer = await screen.findByLabelText(
      /Type instead/i,
      {},
      { timeout: 2000 },
    );
    fireEvent.change(composer, {
      target: { value: "My child gets angry when the routine begins." },
    });
    fireEvent.click(screen.getByRole("button", { name: /Send message/i }));

    expect(
      await screen.findByText("A calmer bedtime", {}, { timeout: 2500 }),
    ).toBeVisible();
    await waitFor(
      () => {
        expect(
          document.querySelector(
            'video[src="https://example.com/bedtime.mp4"]',
          ),
        ).toBeTruthy();
      },
      { timeout: 2500 },
    );

    fireEvent.click(screen.getByRole("button", { name: /Continue in text/i }));
    expect(
      await screen.findByRole("heading", {
        name: /Discuss “A calmer bedtime”/i,
      }),
    ).toBeVisible();
    const followup = screen.getByLabelText(/Your follow-up/i);
    fireEvent.change(followup, {
      target: { value: "What was the main point?" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Send follow-up/i }));
    expect(
      await screen.findByText(/calm and predictable bedtime routines/i),
    ).toBeVisible();
  });
});
