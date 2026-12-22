
"""Штаб ИИ Beta 0.4 — координатор с постоянным хранением данных."""

from __future__ import annotations

import os
import json
import asyncio
from contextlib import asynccontextmanager
from typing import Literal, Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import selectinload

from database import (
    engine,
    AsyncSessionLocal,
    Project,
    Task,
    TaskRun,
    ProviderResult,
    create_db_and_tables,
    close_db,
)

VERSION = "0.4.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await create_db_and_tables()
    yield
    await close_db()


app = FastAPI(
    title="Штаб ИИ — координатор",
    version=VERSION,
    lifespan=lifespan,
)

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
    task_id: int | None = None
    answers: dict[str, str] = Field(default_factory=dict)
    critiques: dict[str, str] = Field(default_factory=dict)
    revisions: dict[str, str] = Field(default_factory=dict)
    provider_selection: list[str] = Field(
        default_factory=lambda: list(PROVIDERS)
    )


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    brief: str = Field(min_length=1, max_length=30000)
    project_id: int | None = None
    mode: Literal["expert", "quick", "research"] = "expert"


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
            data, ensure_ascii=False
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
                "messages": [{"role": "user", "content": prompt}],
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
            json={"contents": [{"parts": [{"text": prompt}]}]},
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
        "database": "enabled",
    }


@app.get("/db-health")
async def db_health():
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
                "connected": False,
                "message": "Не удалось подключиться к PostgreSQL.",
            },
        )


@app.post("/api/projects")
async def create_project(data: ProjectCreate):
    async with AsyncSessionLocal() as session:
        project = Project(
            name=data.name.strip(),
            description=data.description,
        )
        session.add(project)
        await session.commit()
        await session.refresh(project)

        return {
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "status": project.status,
            "created_at": project.created_at,
        }


@app.get("/api/projects")
async def list_projects():
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Project).order_by(Project.created_at.desc())
        )
        projects = result.scalars().all()

        return [
            {
                "id": item.id,
                "name": item.name,
                "description": item.description,
                "status": item.status,
                "created_at": item.created_at,
            }
            for item in projects
        ]


@app.post("/api/tasks")
async def create_task(data: TaskCreate):
    async with AsyncSessionLocal() as session:
        if data.project_id is not None:
            project = await session.get(Project, data.project_id)
            if project is None:
                raise HTTPException(404, "Проект не найден")

        task = Task(
            project_id=data.project_id,
            title=data.title.strip(),
            brief=data.brief.strip(),
            mode=data.mode,
        )

        session.add(task)
        await session.commit()
        await session.refresh(task)

        return {
            "id": task.id,
            "project_id": task.project_id,
            "title": task.title,
            "brief": task.brief,
            "mode": task.mode,
            "status": task.status,
            "created_at": task.created_at,
        }


@app.get("/api/tasks")
async def list_tasks(project_id: int | None = None):
    async with AsyncSessionLocal() as session:
        query = select(Task).order_by(Task.created_at.desc())

        if project_id is not None:
            query = query.where(Task.project_id == project_id)

        result = await session.execute(query)
        tasks = result.scalars().all()

        return [
            {
                "id": item.id,
                "project_id": item.project_id,
                "title": item.title,
                "brief": item.brief,
                "mode": item.mode,
                "status": item.status,
                "created_at": item.created_at,
            }
            for item in tasks
        ]


@app.get("/api/tasks/{task_id}/history")
async def task_history(task_id: int):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Task)
            .where(Task.id == task_id)
            .options(
                selectinload(Task.runs).selectinload(TaskRun.results)
            )
        )
        task = result.scalar_one_or_none()

        if task is None:
            raise HTTPException(404, "Задача не найдена")

        return {
            "task": {
                "id": task.id,
                "title": task.title,
                "brief": task.brief,
                "mode": task.mode,
                "created_at": task.created_at,
            },
            "runs": [
                {
                    "id": run.id,
                    "stage": run.stage,
                    "mode": run.mode,
                    "answers": run.answers,
                    "critiques": run.critiques,
                    "revisions": run.revisions,
                    "created_at": run.created_at,
                    "results": [
                        {
                            "provider": item.provider,
                            "status": item.status,
                            "prompt": item.prompt,
                            "response_text": item.response_text,
                            "error": item.error,
                            "created_at": item.created_at,
                        }
                        for item in run.results
                    ],
                }
                for run in task.runs
            ],
        }


@app.get("/api/providers")
def providers():
    return health()["providers"]


@app.post("/api/run")
async def run_stage(req: RunRequest):
    if not req.title.strip() or not req.brief.strip():
        raise HTTPException(400, "Название и задание обязательны")

    selected = [
        provider
        for provider in req.provider_selection
        if provider in PROVIDERS
    ]

    if not selected:
        raise HTTPException(400, "Не выбраны участники")

    async def one(provider: str):
        prompt = make_prompt(req, provider)

        if not os.getenv(PROVIDERS[provider]["env"], "").strip():
            return {
                "provider": provider,
                "status": "manual",
                "prompt": prompt,
                "text": "",
                "error": "API-ключ не настроен; используй ручной режим.",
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

    async with AsyncSessionLocal() as session:
        if req.task_id is not None:
            task = await session.get(Task, req.task_id)

            if task is None:
                raise HTTPException(404, "Задача не найдена")
        else:
            task = Task(
                title=req.title.strip(),
                brief=req.brief.strip(),
                mode=req.mode,
            )
            session.add(task)
            await session.flush()

        run = TaskRun(
            task_id=task.id,
            stage=req.stage,
            mode=req.mode,
            answers=req.answers,
            critiques=req.critiques,
            revisions=req.revisions,
        )
        session.add(run)
        await session.flush()

        for item in results:
            session.add(
                ProviderResult(
                    run_id=run.id,
                    provider=item["provider"],
                    status=item["status"],
                    prompt=item["prompt"],
                    response_text=item["text"],
                    error=item.get("error"),
                )
            )

        await session.commit()

        saved_task_id = task.id
        saved_run_id = run.id

    return {
        "task_id": saved_task_id,
        "run_id": saved_run_id,
        "stage": req.stage,
        "results": results,
        "manual_count": sum(
            item["status"] != "completed" for item in results
        ),
        "completed_count": sum(
            item["status"] == "completed" for item in results
        ),
        "saved": True,
    }


@app.post("/tasks/prepare")
def prepare(task: dict[str, Any]):
    if (
        not str(task.get("title", "")).strip()
        or not str(task.get("brief", "")).strip()
    ):
        raise HTTPException(400, "title and brief are required")

    return {
        "status": "prepared",
        "task": task,
        "steps": list(STAGE_INSTRUCTIONS),
        "note": "Beta 0.4 persistent storage enabled.",
    }
