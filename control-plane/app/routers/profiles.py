from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
import json
import httpx
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google.auth.transport.requests import Request

from ..database import SessionLocal
from ..models import InfrastructureProfile, ProfileConfig, CredentialRef, Cluster
from ..services.vault_client import get_vault_client

router = APIRouter(prefix="/profiles", tags=["profiles"])

class ProfileCreate(BaseModel):
    project_id: str
    name: str
    provider_type: str
    is_default: bool = False
    config: Dict[str, str] = {}
    credential: Optional[Dict[str, str]] = None  # will be stored in Vault later


class ProfileListItem(BaseModel):
    id: str
    project_id: str
    name: str
    provider_type: str
    is_default: bool
    status: str

class ProfileDetail(BaseModel):
    id: str
    project_id: str
    name: str
    provider_type: str
    is_default: bool
    status: str
    config: Dict[str, Any]


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("", response_model=List[ProfileListItem])
def list_profiles(project_id: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(InfrastructureProfile)
    if project_id:
        q = q.filter(InfrastructureProfile.project_id == project_id)
    rows = q.all()
    return [
        {
            "id": r.id,
            "project_id": r.project_id,
            "name": r.name,
            "provider_type": r.provider_type,
            "is_default": bool(r.is_default),
            "status": r.status,
        }
        for r in rows
    ]


@router.post("")
def create_profile(body: ProfileCreate, db: Session = Depends(get_db)) -> Dict[str, str]:
    if body.provider_type == "onprem":
        raise HTTPException(
            400,
            "On-prem profiles are not used. SSH access is entered when creating a cluster.",
        )
    prof = InfrastructureProfile(
        project_id=body.project_id,
        name=body.name,
        provider_type=body.provider_type,
        is_default=1 if body.is_default else 0,
        status="draft",
    )
    db.add(prof)
    db.flush()

    for k, v in (body.config or {}).items():
        db.add(ProfileConfig(profile_id=prof.id, key=k, value=v))

    if body.credential:
        vault = get_vault_client()
        vault_path = f"kv/infras/{prof.id}/{body.provider_type}"
        if vault.put_secret(vault_path, body.credential):
            db.add(CredentialRef(profile_id=prof.id, vault_path=vault_path))
        else:
            raise HTTPException(400, "Failed to store credentials in Vault")

    db.commit()
    return {"id": prof.id, "status": prof.status}
class ProfileUpdate(BaseModel):
    name: Optional[str] = None
    is_default: Optional[bool] = None
    credential: Optional[Dict[str, str]] = None
    config: Optional[Dict[str, Any]] = None


@router.put("/{profile_id}")
def update_profile(profile_id: str, body: ProfileUpdate, db: Session = Depends(get_db)):
    r = db.query(InfrastructureProfile).filter(InfrastructureProfile.id == profile_id).one_or_none()
    if not r:
        raise HTTPException(404, "Profile not found")
    if body.name is not None:
        r.name = body.name
    if body.is_default is not None:
        r.is_default = 1 if body.is_default else 0
    if body.config:
        # upsert simple key/values
        for k, v in body.config.items():
            existing = db.query(ProfileConfig).filter(ProfileConfig.profile_id == r.id, ProfileConfig.key == k).one_or_none()
            if existing:
                existing.value = str(v)
            else:
                db.add(ProfileConfig(profile_id=r.id, key=k, value=str(v)))
    if body.credential:
        vault = get_vault_client()
        # find or create ref
        cred_ref = db.query(CredentialRef).filter(CredentialRef.profile_id == r.id).one_or_none()
        vault_path = cred_ref.vault_path if cred_ref else f"kv/infras/{r.id}/{r.provider_type}"
        if not vault.put_secret(vault_path, body.credential):
            raise HTTPException(400, "Failed to store credentials in Vault")
        if not cred_ref:
            db.add(CredentialRef(profile_id=r.id, vault_path=vault_path))
    db.commit()
    return {"id": r.id, "name": r.name, "is_default": bool(r.is_default), "status": r.status}


@router.delete("/{profile_id}")
def delete_profile(profile_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    profile = db.query(InfrastructureProfile).filter(InfrastructureProfile.id == profile_id).one_or_none()
    if not profile:
        raise HTTPException(404, "Profile not found")

    db.query(Cluster).filter(Cluster.profile_id == profile.id).update(
        {Cluster.profile_id: None},
        synchronize_session=False,
    )
    db.query(ProfileConfig).filter(ProfileConfig.profile_id == profile.id).delete(synchronize_session=False)
    db.query(CredentialRef).filter(CredentialRef.profile_id == profile.id).delete(synchronize_session=False)
    db.delete(profile)
    db.commit()
    return {"id": profile_id, "deleted": True}


@router.get("/{profile_id}", response_model=ProfileDetail)
def get_profile(profile_id: str, db: Session = Depends(get_db)):
    r = db.query(InfrastructureProfile).filter(InfrastructureProfile.id == profile_id).one_or_none()
    if not r:
        raise HTTPException(404, "Profile not found")
    return {
        "id": r.id,
        "project_id": r.project_id,
        "name": r.name,
        "provider_type": r.provider_type,
        "is_default": bool(r.is_default),
        "status": r.status,
        "config": {c.key: c.value for c in db.query(ProfileConfig).filter(ProfileConfig.profile_id == r.id)},
    }


@router.post("/{profile_id}/validate")
def validate_profile(profile_id: str, db: Session = Depends(get_db)) -> Dict[str, str]:
    r = db.query(InfrastructureProfile).filter(InfrastructureProfile.id == profile_id).one_or_none()
    if not r:
        raise HTTPException(404, "Profile not found")

    if r.provider_type == 'gcp':
        # load config
        cfg_rows = db.query(ProfileConfig).filter(ProfileConfig.profile_id == r.id).all()
        cfg = {c.key: c.value for c in cfg_rows}
        project_id = cfg.get('projectId') or cfg.get('project_id')
        if not project_id:
            raise HTTPException(400, "Missing projectId in profile config")
        # load SA credential from Vault
        cred_ref = db.query(CredentialRef).filter(CredentialRef.profile_id == r.id).one_or_none()
        if not cred_ref:
            raise HTTPException(400, "Missing credentials in Vault")
        vault = get_vault_client()
        secret = vault.get_secret(cred_ref.vault_path)
        if not secret:
            raise HTTPException(400, "Failed to read credentials from Vault")
        try:
            # Accept either wrapped string under 'service_account_json' or raw SA dict
            raw = secret.get('service_account_json') if isinstance(secret, dict) else None
            sa_info = json.loads(raw) if isinstance(raw, str) else (secret if isinstance(secret, dict) else {})
            scopes = ['https://www.googleapis.com/auth/cloud-platform.read-only']
            credentials = service_account.Credentials.from_service_account_info(sa_info, scopes=scopes)
            credentials.refresh(Request())
            crm = build('cloudresourcemanager', 'v1', credentials=credentials, cache_discovery=False)
            resp = crm.projects().get(projectId=project_id).execute()
            if not resp or resp.get('projectId') != project_id:
                raise HTTPException(400, "GCP validation failed: mismatched projectId")
        except Exception as e:
            raise HTTPException(400, f"GCP validation error: {e}")

    r.status = "valid"
    db.commit()
    return {"id": r.id, "status": r.status}
