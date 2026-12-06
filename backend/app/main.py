"""Point d'entrée FastAPI AfriBib."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes_articles import router as articles_router, search_router
from app.config import get_settings

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    description=(
        "API publique de recherche bibliographique en médecine biomédicale africaine.\n\n"
        "Auth par clé API pour les quotas élargis ; voir /docs pour OpenAPI."
    ),
    version="0.1.0",
    docs_url="/docs",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(articles_router)
app.include_router(search_router)


@app.get("/health", tags=["ops"])
def health():
    return {"status": "ok", "version": app.version}
