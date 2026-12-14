from fastapi import APIRouter, Depends, Request
from typing import Dict
from sqlalchemy.orm import Session

from ..database import SessionLocal
from .. import models
from ..services import tenancy

router = APIRouter(prefix="/projects", tags=["projects"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("")
@router.get("/default")
def get_or_create_default_project(request: Request, db: Session = Depends(get_db)) -> Dict[str, str]:
    """Return the default project for the active tenant (or primary org when MT off)."""
    if tenancy.is_multi_tenant_enabled(db):
        org_id = tenancy.resolve_active_organization_id(request, db)
        if org_id:
            project = tenancy.default_project_for_org(db, org_id)
            return {"id": project.id, "name": project.name, "organization_id": org_id}

    org, proj = tenancy.get_or_create_primary_org(db)
    return {"id": proj.id, "name": proj.name, "organization_id": org.id}
