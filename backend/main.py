
"""Штаб ИИ Beta 0.3 — гибридный координатор API + PostgreSQL."""
from __future__ import annotations

import os
import json
import asyncio
from typing import Literal, Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

VERSION = "0.3.0"

app = FastAPI(title="Штаб ИИ — координатор", version=VERSION)

origins = [
    x.strip()
    for x in os.getenv("CORS_ORIGINS", "*").split(",")
    if x.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

PROVIDERS = {
    "ChatGPT": {
        "env": "OPENAI_API_KEY",
        "model_env": "OPENAI_MODEL",
        "default_model": "gpt-4.1-mini",
    },
    "Claude": {
        "env": "ANTHROPIC_API_KEY",
        "model_env": "ANTHROPIC_MODEL",
        "default_model": "claude-3-5-haiku-latest",
    },
    "Gemini": {
        "env": "GEMINI_API_KEY",
        "model_env": "GEMINI_MODEL",
        "default_model": "gemini-2.5-flash",
    },
}

ROLES = {
    "ChatGPT": (
        "Ты координатор-аналитик. Дай структурированный, "
        "проверяемый ответ. Отделяй факты от допущений."
    ),
    "Claude": (
        "Ты независимый технический аудитор. Ищи ошибки, "
        "скрытые предположения, противоречия и риски."
    ),
    "Gemini": (
        "Ты независимый исследователь. Проверяй исходные данные, "
        "альтернативы и недостающие источники. Не выдумывай факты."
    ),
}

STAGE_INSTRUCTIONS = {
    "independent": (
        "Выполни исходную задачу независимо. "
        "Не предполагай, что другие модели уже ответили."
    ),
    "peer_review": (
        "Проведи перекрёстную проверку ответов коллег. "
        "Укажи конкретные ошибки, подтверждённые пункты, "
        "противоречия и вопросы, которые остались открытыми. "
        "Не соглашайся с большинством без доказательств."
    ),
    "revision": (
        "Ответь на критику своего и чужих ответов. "
        "Исправь подтверждённые ошибки, аргументированно "
        "отклони необоснованные замечания и перечисли "
        "оставшиеся разногласия."
    ),
    "arbitration": (
        "Подготовь независимый арбитраж. Не голосуй большинством. "
        "Для каждого важного утверждения укажи статус: "
        "подтверждено, рассчитано, допущение, оспаривается "
        "или неизвестно. Отделяй источники от выводов "
        "и не скрывай разногласия."
    ),
}


class RunRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    brief: str = Field(min_length=1, max_length=30000)
    mode: Literal["expert", "quick", "research"] = "expert"
    stage: Literal[
        "independent",
        "peer_review",
        "revision",
        "arbitration",
    ]
    answers: dict[str, str] = Field(default_factory=dict)
    critiques: dict[str, str] = Field(default_factory=dict)
    revisions: dict[str, str] = Field(default_factory=dict)
    provider_selection: list[str] = Field(
        default_factory=lambda: list(PROVIDERS)
    )


def get_async_database_url() -> str:
    """Подготавливает URL для асинхронного драйвера asyncpg."""
    database_url = os.getenv("DATABASE_URL", "").strip()

    if not database_url:
        raise ValueError("DATABASE_URL is not configured")

    if database_url.startswith("postgres://"):
        database_url = database_url.replace(
            "postgres://",
            "postgresql+asyncpg://",
            1,
        )
    elif database_url.startswith("postgresql://"):
        database_url = database_url.replace(
            "postgresql://",
            "postgresql+asyncpg://",
            1,
        )

    return database_url


async def call_openai(key: str, model: str, prompt: str) -> str:
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model, "input": prompt},
        )

        if response.status_code >= 400:
            raise RuntimeError(
                f"OpenAI API {response.status_code}: "
                f"{response.text[:700]}"
            )

        data = response.json()
        chunks = []

        for item in data.get("output", []):
            for part in item.get("content", []):
                if part.get("type") == "output_text":
                    chunks.append(part.get("text", ""))

        return "\n".join(chunks).strip() or json.dumps(
            data,
            ensure_ascii=False,
        )[:5000]


async def call_anthropic(key: str, model: str, prompt: str) -> str:
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": model,
                "max_tokens": 5000,
                "messages": [
                    {"role": "user", "content": prompt}
                ],
            },
        )

        if response.status_code >= 400:
            raise RuntimeError(
                f"Anthropic API {response.status_code}: "
                f"{response.text[:700]}"
            )

        data = response.json()

        return "\n".join(
            item.get("text", "")
            for item in data.get("content", [])
            if item.get("type") == "text"
        ).strip()


async def call_gemini(key: str, model: str, prompt: str) -> str:
    async with httpx.AsyncClient(timeout=120) as client:
        url = (
            "https://generativelanguage.googleapis.com/"
            f"v1beta/models/{model}:generateContent?key={key}"
        )

        response = await client.post(
            url,
            json={
                "contents": [
                    {"parts": [{"text": prompt}]}
                ]
            },
        )

        if response.status_code >= 400:
            raise RuntimeError(
                f"Gemini API {response.status_code}: "
                f"{response.text[:700]}"
            )

        data = response.json()

        return "\n".join(
            part.get("text", "")
            for candidate in data.get("candidates", [])
            for part in candidate.get("content", {}).get("parts", [])
        ).strip()


async def invoke(provider: str, prompt: str) -> str:
    config = PROVIDERS[provider]
    key = os.getenv(config["env"], "").strip()

    if not key:
        raise RuntimeError("API-ключ не настроен")

    model = os.getenv(
        config["model_env"],
        config["default_model"],
    )

    if provider == "ChatGPT":
        return await call_openai(key, model, prompt)

    if provider == "Claude":
        return await call_anthropic(key, model, prompt)

    return await call_gemini(key, model, prompt)


def make_prompt(req: RunRequest, provider: str) -> str:
    parts = [
        f"РОЛЬ: {ROLES[provider]}",
        f"ЭТАП: {STAGE_INSTRUCTIONS[req.stage]}",
        f"РЕЖИМ ЗАДАЧИ: {req.mode}",
        f"НАЗВАНИЕ: {req.title}",
        f"ИСХОДНОЕ ЗАДАНИЕ:\n{req.brief}",
    ]

    if req.stage != "independent":
        if req.answers:
            parts.append(
                "ОТВЕТЫ УЧАСТНИКОВ:\n"
                + "\n\n".join(
                    f"[{key}]\n{value}"
                    for key, value in req.answers.items()
                    if value.strip()
                )
            )

        if req.critiques:
            parts.append(
                "КРИТИКА:\n"
                + "\n\n".join(
                    f"[{key}]\n{value}"
                    for key, value in req.critiques.items()
                    if value.strip()
                )
            )

        if req.revisions:
            parts.append(
                "ПОВТОРНЫЕ ОТВЕТЫ:\n"
                + "\n\n".join(
                    f"[{key}]\n{value}"
                    for key, value in req.revisions.items()
                    if value.strip()
                )
            )

    parts.append(
        "ПРАВИЛА: не выдумывай источники, измерения, цитаты "
        "и результаты инструментов. Если данных нет — прямо "
        "укажи это. Указывай неопределённость и проверяемые основания."
    )

    return "\n\n".join(parts)


@app.get("/health")
def health():
    return {
        "ok": True,
        "version": VERSION,
        "providers": {
            name: {
                "configured": bool(os.getenv(config["env"])),
                "model": os.getenv(
                    config["model_env"],
                    config["default_model"],
                ),
            }
            for name, config in PROVIDERS.items()
        },
        "hybrid_mode": True,
    }


@app.get("/db-health")
async def db_health():
    """Проверяет реальное соединение с PostgreSQL запросом SELECT 1."""
    try:
        database_url = get_async_database_url()
    except ValueError:
        raise HTTPException(
            status_code=503,
            detail={
                "ok": False,
                "configured": False,
                "connected": False,
                "message": "DATABASE_URL не настроен",
            },
        )

    engine = create_async_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={"timeout": 10},
    )

    try:
        async with engine.connect() as connection:
            result = await connection.execute(text("SELECT 1"))
            value = result.scalar_one()

        return {
            "ok": True,
            "configured": True,
            "connected": True,
            "database": "PostgreSQL",
            "test_query": value,
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail={
                "ok": False,
                "configured": True,
                "connected": False,
                "message": (
                    "Не удалось подключиться к PostgreSQL. "
                    "Проверь настройки DATABASE_URL и доступность БД."
                ),
            },
        )

    finally:
        await engine.dispose()


@app.get("/api/providers")
def providers():
    return health()["providers"]


@app.post("/api/run")
async def run_stage(req: RunRequest):
    if not req.title.strip() or not req.brief.strip():
        raise HTTPException(
            400,
            "Название и задание обязательны",
        )

    selected = [
        provider
        for provider in req.provider_selection
        if provider in PROVIDERS
    ]

    if not selected:
        raise HTTPException(400, "Не выбраны участники")

    async def one(provider: str):
        prompt = make_prompt(req, provider)

        if not os.getenv(
            PROVIDERS[provider]["env"],
            "",
        ).strip():
            return {
                "provider": provider,
                "status": "manual",
                "prompt": prompt,
                "text": "",
                "error": (
                    "API-ключ не настроен; используй ручной режим."
                ),
            }

        try:
            result_text = await invoke(provider, prompt)

            return {
                "provider": provider,
                "status": "completed",
                "prompt": prompt,
                "text": result_text,
                "error": None,
            }

        except Exception as error:
            return {
                "provider": provider,
                "status": "error",
                "prompt": prompt,
                "text": "",
                "error": str(error),
                "fallback": "manual",
            }

    results = await asyncio.gather(
        *(one(provider) for provider in selected)
    )

    return {
        "stage": req.stage,
        "results": results,
        "manual_count": sum(
            item["status"] != "completed"
            for item in results
        ),
        "completed_count": sum(
            item["status"] == "completed"
            for item in results
        ),
    }


@app.post("/tasks/prepare")
def prepare(task: dict[str, Any]):
    if (
        not str(task.get("title", "")).strip()
        or not str(task.get("brief", "")).strip()
    ):
        raise HTTPException(
            400,
            "title and brief are required",
        )

    return {
        "status": "prepared",
        "task": task,
        "steps": list(STAGE_INSTRUCTIONS),
        "note": "Beta 0.3 PostgreSQL connectivity check enabled.",
    }
