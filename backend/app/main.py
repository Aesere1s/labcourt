from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.agent_routes import router as agent_router
from app.api.crud_routes import router as crud_router
from app.api.run_routes import router as run_router
from app.services.local_repository import LocalRepository


CONTRACT_VERSION = "paperprobe-contract-0.1"
SERVICE_VERSION = "paperprobe-backend-0.1.0"

app = FastAPI(
    title="PaperProbe-LabTrace Backend",
    description="B 模块：论文数据核验 Agent 与确定性工具后端。",
    version=SERVICE_VERSION,
)
app.state.repository = LocalRepository()
app.state.store = app.state.repository
app.include_router(crud_router)
app.include_router(run_router)
app.include_router(agent_router)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """返回服务健康状态。"""
    return {
        "status": "ok",
        "service": "paperprobe-backend",
        "service_version": SERVICE_VERSION,
        "contract_version": CONTRACT_VERSION,
    }


@app.get("/version", tags=["system"])
def version() -> dict[str, str]:
    """返回服务和契约版本。"""
    return {
        "service_version": SERVICE_VERSION,
        "contract_version": CONTRACT_VERSION,
    }
