"""
API Router for SSL/TLS Certificate Management.
"""
import os
import subprocess
import tempfile
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import SSLCertificate, SSLConfiguration, Cluster, Node, Job


def get_db():
    if SessionLocal is None:
        from ..database import get_session_local
        session_local = get_session_local()
        if session_local is None:
            raise Exception("Database not configured")
        db = session_local()
    else:
        db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

router = APIRouter(prefix="/ssl", tags=["ssl"])


def _store_private_key_in_vault(cluster_id: str, cert_id: str, private_key_pem: str) -> str:
    """Persist private key in Vault; return KV path (no mount prefix)."""
    path = f"ssl/{cluster_id}/{cert_id}"
    from ..services.vault_client import get_vault_client

    vault = get_vault_client()
    if not vault or not vault.put_secret(path, {"private_key_pem": private_key_pem}):
        raise HTTPException(503, "Vault unavailable; cannot store SSL private key")
    return path


# ============================================================================
# Pydantic Models
# ============================================================================
class SSLConfigUpdate(BaseModel):
    ssl_enabled: bool = True
    ssl_mode: str = "require"  # disable, allow, prefer, require, verify-ca, verify-full
    require_client_cert: bool = False
    min_tls_version: str = "TLSv1.2"
    cipher_suites: Optional[str] = None


class GenerateCertRequest(BaseModel):
    common_name: str
    validity_days: int = 365
    organization: Optional[str] = "MonitrixDB"
    organizational_unit: Optional[str] = "Database"
    country: Optional[str] = "ID"
    state: Optional[str] = None
    locality: Optional[str] = None
    san_dns: List[str] = []  # Subject Alternative Names (DNS)
    san_ips: List[str] = []  # Subject Alternative Names (IP)


class UploadCertRequest(BaseModel):
    cert_type: str  # ca, server, client
    certificate_pem: str
    private_key_pem: Optional[str] = None  # Not required for CA


# ============================================================================
# SSL Configuration Endpoints
# ============================================================================
@router.get("/clusters/{cluster_id}/config")
def get_ssl_config(cluster_id: str, db: Session = Depends(get_db)):
    """Get SSL configuration for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    config = db.query(SSLConfiguration).filter(
        SSLConfiguration.cluster_id == cluster_id
    ).first()
    
    if not config:
        # Return default config
        return {
            "cluster_id": cluster_id,
            "ssl_enabled": False,
            "ssl_mode": "prefer",
            "require_client_cert": False,
            "min_tls_version": "TLSv1.2",
            "cipher_suites": None,
            "ca_cert_id": None,
            "server_cert_id": None,
        }
    
    return {
        "id": str(config.id),
        "cluster_id": cluster_id,
        "ssl_enabled": config.ssl_enabled,
        "ssl_mode": config.ssl_mode,
        "require_client_cert": config.require_client_cert,
        "min_tls_version": config.min_tls_version,
        "cipher_suites": config.cipher_suites,
        "ca_cert_id": str(config.ca_cert_id) if config.ca_cert_id else None,
        "server_cert_id": str(config.server_cert_id) if config.server_cert_id else None,
        "created_at": config.created_at.isoformat() if config.created_at else None,
        "updated_at": config.updated_at.isoformat() if config.updated_at else None,
    }


@router.put("/clusters/{cluster_id}/config")
def update_ssl_config(
    cluster_id: str,
    update: SSLConfigUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """Update SSL configuration for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    # Validate ssl_mode
    valid_modes = ["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]
    if update.ssl_mode not in valid_modes:
        raise HTTPException(400, f"Invalid ssl_mode. Must be one of: {valid_modes}")
    
    config = db.query(SSLConfiguration).filter(
        SSLConfiguration.cluster_id == cluster_id
    ).first()
    
    if not config:
        config = SSLConfiguration(
            id=str(uuid4()),
            cluster_id=cluster_id,
        )
        db.add(config)
    
    config.ssl_enabled = update.ssl_enabled
    config.ssl_mode = update.ssl_mode
    config.require_client_cert = update.require_client_cert
    config.min_tls_version = update.min_tls_version
    config.cipher_suites = update.cipher_suites
    
    db.commit()
    
    # Queue Ansible task to apply SSL configuration
    if update.ssl_enabled:
        job = Job(
            id=str(uuid4()),
            type="apply_ssl_config",
            cluster_id=cluster_id,
            payload={
                "ssl_mode": update.ssl_mode,
                "require_client_cert": update.require_client_cert,
                "min_tls_version": update.min_tls_version,
            },
            status="queued",
        )
        db.add(job)
        db.commit()
        
        # background_tasks.add_task(apply_ssl_configuration, str(job.id))
    
    return {"message": "SSL configuration updated successfully"}


# ============================================================================
# Certificate Management Endpoints
# ============================================================================
@router.get("/clusters/{cluster_id}/certificates")
def list_certificates(cluster_id: str, db: Session = Depends(get_db)):
    """List all certificates for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    certs = db.query(SSLCertificate).filter(
        SSLCertificate.cluster_id == cluster_id
    ).order_by(SSLCertificate.created_at.desc()).all()
    
    return {
        "certificates": [
            {
                "id": str(c.id),
                "cert_type": c.cert_type,
                "common_name": c.common_name,
                "subject": c.subject,
                "issuer": c.issuer,
                "serial_number": c.serial_number,
                "not_before": c.not_before.isoformat() if c.not_before else None,
                "not_after": c.not_after.isoformat() if c.not_after else None,
                "fingerprint_sha256": c.fingerprint_sha256,
                "status": c.status,
                "days_until_expiry": (c.not_after - datetime.now(timezone.utc)).days if c.not_after else None,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in certs
        ]
    }


@router.post("/clusters/{cluster_id}/certificates/generate")
def generate_certificate(
    cluster_id: str,
    request: GenerateCertRequest,
    db: Session = Depends(get_db)
):
    """Generate a new self-signed certificate or CA certificate."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    try:
        # Generate certificate using OpenSSL
        cert_pem, key_pem, cert_info = _generate_certificate(
            common_name=request.common_name,
            validity_days=request.validity_days,
            organization=request.organization,
            organizational_unit=request.organizational_unit,
            country=request.country,
            state=request.state,
            locality=request.locality,
            san_dns=request.san_dns,
            san_ips=request.san_ips,
        )
        
        # Determine cert type
        cert_type = "server"
        if "CA" in request.common_name.upper():
            cert_type = "ca"
        elif "client" in request.common_name.lower():
            cert_type = "client"
        
        cert_id = str(uuid4())
        vault_path = _store_private_key_in_vault(cluster_id, cert_id, key_pem)

        # Store certificate (private key only in Vault)
        cert = SSLCertificate(
            id=cert_id,
            cluster_id=cluster_id,
            cert_type=cert_type,
            common_name=request.common_name,
            subject=cert_info.get("subject"),
            issuer=cert_info.get("issuer"),
            serial_number=cert_info.get("serial_number"),
            not_before=cert_info.get("not_before"),
            not_after=cert_info.get("not_after"),
            fingerprint_sha256=cert_info.get("fingerprint"),
            certificate_pem=cert_pem,
            private_key_vault_path=vault_path,
            status="active",
        )

        db.add(cert)
        db.commit()

        return {
            "id": str(cert.id),
            "cert_type": cert_type,
            "common_name": request.common_name,
            "certificate_pem": cert_pem,
            "private_key_pem": key_pem,  # Only returned on generation
            "private_key_vault_path": vault_path,
            "not_before": cert_info.get("not_before").isoformat() if cert_info.get("not_before") else None,
            "not_after": cert_info.get("not_after").isoformat() if cert_info.get("not_after") else None,
            "fingerprint_sha256": cert_info.get("fingerprint"),
            "message": "Certificate generated successfully. Private key stored in Vault; save the returned key securely.",
        }
        
    except Exception as e:
        raise HTTPException(500, f"Failed to generate certificate: {str(e)}")


@router.post("/clusters/{cluster_id}/certificates/upload")
def upload_certificate(
    cluster_id: str,
    request: UploadCertRequest,
    db: Session = Depends(get_db)
):
    """Upload an existing certificate."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    try:
        # Parse certificate to extract info
        cert_info = _parse_certificate(request.certificate_pem)
        
        cert_id = str(uuid4())
        vault_path = None
        if request.private_key_pem:
            vault_path = _store_private_key_in_vault(cluster_id, cert_id, request.private_key_pem)

        cert = SSLCertificate(
            id=cert_id,
            cluster_id=cluster_id,
            cert_type=request.cert_type,
            common_name=cert_info.get("common_name", "Unknown"),
            subject=cert_info.get("subject"),
            issuer=cert_info.get("issuer"),
            serial_number=cert_info.get("serial_number"),
            not_before=cert_info.get("not_before"),
            not_after=cert_info.get("not_after"),
            fingerprint_sha256=cert_info.get("fingerprint"),
            certificate_pem=request.certificate_pem,
            private_key_vault_path=vault_path,
            status="active",
        )

        db.add(cert)
        db.commit()

        return {
            "id": str(cert.id),
            "private_key_vault_path": vault_path,
            "message": "Certificate uploaded successfully",
        }
        
    except Exception as e:
        raise HTTPException(500, f"Failed to upload certificate: {str(e)}")


@router.delete("/clusters/{cluster_id}/certificates/{cert_id}")
def delete_certificate(cluster_id: str, cert_id: str, db: Session = Depends(get_db)):
    """Delete a certificate."""
    cert = db.query(SSLCertificate).filter(
        SSLCertificate.id == cert_id,
        SSLCertificate.cluster_id == cluster_id
    ).first()
    
    if not cert:
        raise HTTPException(404, "Certificate not found")
    
    # Check if certificate is in use
    config = db.query(SSLConfiguration).filter(
        SSLConfiguration.cluster_id == cluster_id
    ).first()
    
    if config:
        if str(config.ca_cert_id) == cert_id or str(config.server_cert_id) == cert_id:
            raise HTTPException(400, "Certificate is currently in use. Update SSL configuration first.")
    
    db.delete(cert)
    db.commit()
    
    return {"message": "Certificate deleted successfully"}


@router.post("/clusters/{cluster_id}/certificates/{cert_id}/set-active")
def set_certificate_active(
    cluster_id: str,
    cert_id: str,
    cert_role: str,  # ca or server
    db: Session = Depends(get_db)
):
    """Set a certificate as the active CA or server certificate."""
    cert = db.query(SSLCertificate).filter(
        SSLCertificate.id == cert_id,
        SSLCertificate.cluster_id == cluster_id
    ).first()
    
    if not cert:
        raise HTTPException(404, "Certificate not found")
    
    if cert_role not in ["ca", "server"]:
        raise HTTPException(400, "cert_role must be 'ca' or 'server'")
    
    config = db.query(SSLConfiguration).filter(
        SSLConfiguration.cluster_id == cluster_id
    ).first()
    
    if not config:
        config = SSLConfiguration(
            id=str(uuid4()),
            cluster_id=cluster_id,
        )
        db.add(config)
    
    if cert_role == "ca":
        config.ca_cert_id = cert_id
    else:
        config.server_cert_id = cert_id
    
    db.commit()
    
    return {"message": f"Certificate set as active {cert_role} certificate"}


@router.get("/clusters/{cluster_id}/certificates/{cert_id}/download")
def download_certificate(cluster_id: str, cert_id: str, db: Session = Depends(get_db)):
    """Download certificate PEM."""
    cert = db.query(SSLCertificate).filter(
        SSLCertificate.id == cert_id,
        SSLCertificate.cluster_id == cluster_id
    ).first()
    
    if not cert:
        raise HTTPException(404, "Certificate not found")
    
    return {
        "certificate_pem": cert.certificate_pem,
        "common_name": cert.common_name,
        "cert_type": cert.cert_type,
    }


@router.get("/clusters/{cluster_id}/certificates/expiry-monitoring")
def get_certificate_expiry_monitoring(cluster_id: str, db: Session = Depends(get_db)):
    """Get certificate expiry monitoring information."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    certs = db.query(SSLCertificate).filter(
        SSLCertificate.cluster_id == cluster_id,
        SSLCertificate.status == "active"
    ).all()
    
    now = datetime.now(timezone.utc)
    warning_days = 30  # Warn if expiring within 30 days
    critical_days = 7   # Critical if expiring within 7 days
    
    monitoring = {
        "total_certificates": len(certs),
        "expiring_soon": [],
        "expired": [],
        "expiring_in_30_days": [],
        "expiring_in_7_days": [],
        "healthy": [],
    }
    
    for cert in certs:
        if not cert.not_after:
            continue
        
        days_until_expiry = (cert.not_after - now).days
        
        cert_info = {
            "id": str(cert.id),
            "common_name": cert.common_name,
            "cert_type": cert.cert_type,
            "not_after": cert.not_after.isoformat(),
            "days_until_expiry": days_until_expiry,
        }
        
        if days_until_expiry < 0:
            cert.status = "expired"
            db.commit()
            monitoring["expired"].append(cert_info)
        elif days_until_expiry <= critical_days:
            monitoring["expiring_in_7_days"].append(cert_info)
            monitoring["expiring_soon"].append(cert_info)
        elif days_until_expiry <= warning_days:
            monitoring["expiring_in_30_days"].append(cert_info)
            monitoring["expiring_soon"].append(cert_info)
        else:
            monitoring["healthy"].append(cert_info)
    
    return monitoring


@router.post("/clusters/{cluster_id}/certificates/{cert_id}/rotate")
def rotate_certificate(
    cluster_id: str,
    cert_id: str,
    validity_days: int = 365,
    db: Session = Depends(get_db)
):
    """Rotate a certificate by generating a new one and replacing the old one."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    old_cert = db.query(SSLCertificate).filter(
        SSLCertificate.id == cert_id,
        SSLCertificate.cluster_id == cluster_id
    ).first()
    
    if not old_cert:
        raise HTTPException(404, "Certificate not found")
    
    # Check if certificate is in use
    config = db.query(SSLConfiguration).filter(
        SSLConfiguration.cluster_id == cluster_id
    ).first()
    
    is_in_use = False
    cert_role = None
    if config:
        if str(config.ca_cert_id) == cert_id:
            is_in_use = True
            cert_role = "ca"
        elif str(config.server_cert_id) == cert_id:
            is_in_use = True
            cert_role = "server"
    
    try:
        # Generate new certificate with same common name
        cert_pem, key_pem, cert_info = _generate_certificate(
            common_name=old_cert.common_name,
            validity_days=validity_days,
        )
        
        new_cert_id = str(uuid4())
        vault_path = _store_private_key_in_vault(cluster_id, new_cert_id, key_pem)

        # Create new certificate
        new_cert = SSLCertificate(
            id=new_cert_id,
            cluster_id=cluster_id,
            cert_type=old_cert.cert_type,
            common_name=old_cert.common_name,
            subject=cert_info.get("subject"),
            issuer=cert_info.get("issuer"),
            serial_number=cert_info.get("serial_number"),
            not_before=cert_info.get("not_before"),
            not_after=cert_info.get("not_after"),
            fingerprint_sha256=cert_info.get("fingerprint"),
            certificate_pem=cert_pem,
            private_key_vault_path=vault_path,
            status="active",
        )
        
        db.add(new_cert)
        
        # Mark old certificate as revoked
        old_cert.status = "revoked"
        
        # If certificate is in use, update configuration
        if is_in_use and config:
            if cert_role == "ca":
                config.ca_cert_id = new_cert.id
            elif cert_role == "server":
                config.server_cert_id = new_cert.id
        
        db.commit()
        
        return {
            "old_certificate_id": str(old_cert.id),
            "new_certificate_id": str(new_cert.id),
            "certificate_pem": cert_pem,
            "private_key_pem": key_pem,
            "auto_applied": is_in_use,
            "message": "Certificate rotated successfully. Save the private key securely!" if not is_in_use else "Certificate rotated and automatically applied to cluster configuration.",
        }
        
    except Exception as e:
        db.rollback()
        raise HTTPException(500, f"Failed to rotate certificate: {str(e)}")


@router.post("/clusters/{cluster_id}/certificates/auto-rotate")
def auto_rotate_expiring_certificates(
    cluster_id: str,
    days_before_expiry: int = 30,
    validity_days: int = 365,
    db: Session = Depends(get_db)
):
    """Automatically rotate certificates that are expiring within specified days."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    now = datetime.now(timezone.utc)
    expiry_threshold = now + timedelta(days=days_before_expiry)
    
    certs = db.query(SSLCertificate).filter(
        SSLCertificate.cluster_id == cluster_id,
        SSLCertificate.status == "active",
        SSLCertificate.not_after <= expiry_threshold,
        SSLCertificate.not_after > now  # Not already expired
    ).all()
    
    rotated = []
    errors = []
    
    for cert in certs:
        try:
            # Rotate certificate
            result = rotate_certificate(
                cluster_id=cluster_id,
                cert_id=str(cert.id),
                validity_days=validity_days,
                db=db
            )
            rotated.append({
                "old_certificate_id": str(cert.id),
                "new_certificate_id": result["new_certificate_id"],
                "common_name": cert.common_name,
            })
        except Exception as e:
            errors.append({
                "certificate_id": str(cert.id),
                "common_name": cert.common_name,
                "error": str(e),
            })
    
    return {
        "rotated_count": len(rotated),
        "error_count": len(errors),
        "rotated": rotated,
        "errors": errors,
    }


# ============================================================================
# Apply SSL to Cluster
# ============================================================================
@router.post("/clusters/{cluster_id}/apply")
def apply_ssl_to_cluster(
    cluster_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """Apply SSL configuration to all cluster nodes."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")

    from ..services.engine_support import is_mysql_family, is_postgres_family

    if not (is_postgres_family(cluster) or is_mysql_family(cluster)):
        raise HTTPException(400, f"SSL apply is not supported for engine '{cluster.engine}'.")

    config = db.query(SSLConfiguration).filter(
        SSLConfiguration.cluster_id == cluster_id
    ).first()
    
    if not config or not config.ssl_enabled:
        raise HTTPException(400, "SSL is not enabled for this cluster")
    
    if not config.ca_cert_id or not config.server_cert_id:
        raise HTTPException(400, "CA and server certificates must be configured before applying SSL")
    
    # Create job to apply SSL
    job = Job(
        id=str(uuid4()),
        type="apply_ssl_config",
        cluster_id=cluster_id,
        payload={
            "ssl_mode": config.ssl_mode,
            "require_client_cert": config.require_client_cert,
            "min_tls_version": config.min_tls_version,
            "ca_cert_id": str(config.ca_cert_id),
            "server_cert_id": str(config.server_cert_id),
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    # Dispatch Celery task
    from ..celery_app import celery_app
    celery_app.send_task("tasks.ssl.apply_ssl_config", args=[str(job.id)])
    
    return {
        "job_id": str(job.id),
        "message": "SSL configuration job queued",
    }


# ============================================================================
# Helper Functions
# ============================================================================
def _generate_certificate(
    common_name: str,
    validity_days: int = 365,
    organization: str = "MonitrixDB",
    organizational_unit: str = "Database",
    country: str = "ID",
    state: Optional[str] = None,
    locality: Optional[str] = None,
    san_dns: List[str] = None,
    san_ips: List[str] = None,
) -> tuple:
    """Generate a self-signed certificate using OpenSSL."""
    
    with tempfile.TemporaryDirectory() as tmpdir:
        key_path = os.path.join(tmpdir, "key.pem")
        cert_path = os.path.join(tmpdir, "cert.pem")
        config_path = os.path.join(tmpdir, "openssl.cnf")
        
        # Build subject
        subject_parts = [f"/CN={common_name}"]
        if organization:
            subject_parts.append(f"/O={organization}")
        if organizational_unit:
            subject_parts.append(f"/OU={organizational_unit}")
        if country:
            subject_parts.append(f"/C={country}")
        if state:
            subject_parts.append(f"/ST={state}")
        if locality:
            subject_parts.append(f"/L={locality}")
        subject = "".join(subject_parts)
        
        # Create OpenSSL config for SANs
        san_entries = []
        if san_dns:
            for i, dns in enumerate(san_dns):
                san_entries.append(f"DNS.{i+1} = {dns}")
        if san_ips:
            for i, ip in enumerate(san_ips):
                san_entries.append(f"IP.{i+1} = {ip}")
        
        config_content = f"""
[req]
default_bits = 4096
prompt = no
default_md = sha256
distinguished_name = dn
x509_extensions = v3_req

[dn]
CN = {common_name}
{"O = " + organization if organization else ""}
{"OU = " + organizational_unit if organizational_unit else ""}
{"C = " + country if country else ""}

[v3_req]
basicConstraints = CA:{"TRUE" if "CA" in common_name.upper() else "FALSE"}
keyUsage = digitalSignature, keyEncipherment{"" if "CA" not in common_name.upper() else ", keyCertSign, cRLSign"}
extendedKeyUsage = serverAuth, clientAuth
{f"subjectAltName = @alt_names" if san_entries else ""}

{"[alt_names]" if san_entries else ""}
{chr(10).join(san_entries)}
"""
        
        with open(config_path, 'w') as f:
            f.write(config_content)
        
        # Generate private key
        subprocess.run([
            "openssl", "genrsa", "-out", key_path, "4096"
        ], check=True, capture_output=True)
        
        # Generate certificate
        subprocess.run([
            "openssl", "req", "-new", "-x509",
            "-key", key_path,
            "-out", cert_path,
            "-days", str(validity_days),
            "-config", config_path,
        ], check=True, capture_output=True)
        
        # Read generated files
        with open(key_path, 'r') as f:
            key_pem = f.read()
        with open(cert_path, 'r') as f:
            cert_pem = f.read()
        
        # Get certificate info
        cert_info = _parse_certificate(cert_pem)
        
        return cert_pem, key_pem, cert_info


def _parse_certificate(cert_pem: str) -> Dict[str, Any]:
    """Parse certificate PEM and extract information."""
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.pem', delete=False) as f:
        f.write(cert_pem)
        cert_path = f.name
    
    try:
        # Get certificate text
        result = subprocess.run([
            "openssl", "x509", "-in", cert_path, "-noout", "-text"
        ], capture_output=True, text=True)
        cert_text = result.stdout
        
        # Get fingerprint
        result = subprocess.run([
            "openssl", "x509", "-in", cert_path, "-noout", "-fingerprint", "-sha256"
        ], capture_output=True, text=True)
        fingerprint = result.stdout.strip().replace("sha256 Fingerprint=", "").replace("SHA256 Fingerprint=", "")
        
        # Get dates
        result = subprocess.run([
            "openssl", "x509", "-in", cert_path, "-noout", "-startdate", "-enddate"
        ], capture_output=True, text=True)
        dates = result.stdout
        
        # Parse dates
        not_before = None
        not_after = None
        for line in dates.split('\n'):
            if 'notBefore=' in line:
                date_str = line.split('=')[1].strip()
                not_before = datetime.strptime(date_str, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
            elif 'notAfter=' in line:
                date_str = line.split('=')[1].strip()
                not_after = datetime.strptime(date_str, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        
        # Get subject
        result = subprocess.run([
            "openssl", "x509", "-in", cert_path, "-noout", "-subject"
        ], capture_output=True, text=True)
        subject = result.stdout.strip().replace("subject=", "").replace("subject= ", "")
        
        # Get issuer
        result = subprocess.run([
            "openssl", "x509", "-in", cert_path, "-noout", "-issuer"
        ], capture_output=True, text=True)
        issuer = result.stdout.strip().replace("issuer=", "").replace("issuer= ", "")
        
        # Get serial
        result = subprocess.run([
            "openssl", "x509", "-in", cert_path, "-noout", "-serial"
        ], capture_output=True, text=True)
        serial = result.stdout.strip().replace("serial=", "")
        
        # Extract CN from subject
        common_name = "Unknown"
        for part in subject.split(','):
            part = part.strip()
            if part.startswith('CN=') or part.startswith('CN ='):
                common_name = part.split('=')[1].strip()
                break
        
        return {
            "common_name": common_name,
            "subject": subject,
            "issuer": issuer,
            "serial_number": serial,
            "not_before": not_before,
            "not_after": not_after,
            "fingerprint": fingerprint,
        }
        
    finally:
        os.unlink(cert_path)

