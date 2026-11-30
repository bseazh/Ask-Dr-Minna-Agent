"""Unified minna-core business API assembling all 6 independent domain routers."""
from __future__ import annotations

from fastapi import FastAPI

from minna.domains.auth_consent.router import router as auth_consent_router
from minna.domains.catalog.router import router as catalog_router
from minna.domains.knowledge.router import router as knowledge_router
from minna.domains.plans_reports.router import router as plans_reports_router
from minna.domains.safety_admin.router import router as safety_admin_router
from minna.domains.sessions_ledger.router import router as sessions_ledger_router


def create_app() -> FastAPI:
    app = FastAPI(
        title="Ask Dr Minna Business API",
        version="0.1.0-skeleton",
        description="Domain-isolated skeleton for multi-agent parallel development.",
    )
    app.include_router(auth_consent_router)
    app.include_router(catalog_router)
    app.include_router(knowledge_router)
    app.include_router(sessions_ledger_router)
    app.include_router(plans_reports_router)
    app.include_router(safety_admin_router)

    @app.get("/api/v1/health")
    def health():
        return {
            "status": "ok",
            "domains": [
                "auth_consent",
                "catalog",
                "knowledge",
                "sessions_ledger",
                "plans_reports",
                "safety_admin",
            ],
            "ladder": ["L1_TEXT", "L2_WEB_VOICE", "L3_DIGITAL_HUMAN"],
        }

    return app


app = create_app()
