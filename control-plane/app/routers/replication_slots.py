"""
Replication Slots Management Router
Manages PostgreSQL replication slots
"""
from fastapi import APIRouter, Depends, HTTPException, Body
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import get_cluster_connection_string, open_postgres
from psycopg import connect
from psycopg.rows import dict_row
from urllib.parse import urlparse
from psycopg.errors import OperationalError, InsufficientPrivilege, ProgrammingError
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/replication/slots", tags=["replication-slots"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("")
def get_replication_slots(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get replication slots for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Replication slots only supported for PostgreSQL")
    
    try:
        # Get primary node
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection to cluster")
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT 
                        slot_name,
                        plugin,
                        slot_type,
                        datoid,
                        database,
                        temporary,
                        active,
                        active_pid,
                        xmin,
                        catalog_xmin,
                        restart_lsn,
                        confirmed_flush_lsn,
                        pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) as lag_size,
                        pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn) as lag_bytes
                    FROM pg_replication_slots
                    ORDER BY slot_name
                """)
                slots = []
                for row in cur.fetchall():
                    slot = dict(row)
                    # Convert numeric types
                    if slot.get('lag_bytes') is not None:
                        slot['lag_bytes'] = int(slot['lag_bytes']) if slot['lag_bytes'] else 0
                    if slot.get('active_pid') is not None:
                        slot['active_pid'] = int(slot['active_pid']) if slot['active_pid'] else None
                    slots.append(slot)
                
            return {
                "cluster_id": cluster_id,
                "slots": slots,
                "count": len(slots)
            }
        finally:
            conn.close()
            
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to view replication slots")
    except Exception as e:
        logger.error(f"Error getting replication slots: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get replication slots: {str(e)}")


@router.post("")
def create_replication_slot(
    cluster_id: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Create a replication slot."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Replication slots only supported for PostgreSQL")
    
    slot_name = req.get("slot_name")
    slot_type = req.get("slot_type", "physical")  # physical or logical
    plugin = req.get("plugin")  # Required for logical slots
    
    if not slot_name:
        raise HTTPException(status_code=400, detail="slot_name is required")
    
    if slot_type == "logical" and not plugin:
        raise HTTPException(status_code=400, detail="plugin is required for logical replication slots")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection to cluster")
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                if slot_type == "logical":
                    cur.execute(
                        "SELECT * FROM pg_create_logical_replication_slot(%s, %s)",
                        (slot_name, plugin)
                    )
                else:
                    cur.execute(
                        "SELECT * FROM pg_create_physical_replication_slot(%s)",
                        (slot_name,)
                    )
                
                result = cur.fetchone()
                
                return {
                    "success": True,
                    "slot_name": slot_name,
                    "slot_type": slot_type,
                    "message": f"Replication slot '{slot_name}' created successfully"
                }
        finally:
            conn.close()
            
    except ProgrammingError as e:
        if "already exists" in str(e).lower():
            raise HTTPException(status_code=409, detail=f"Replication slot '{slot_name}' already exists")
        raise HTTPException(status_code=400, detail=f"Failed to create replication slot: {str(e)}")
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to create replication slots")
    except Exception as e:
        logger.error(f"Error creating replication slot: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to create replication slot: {str(e)}")


@router.delete("/{slot_name}")
def drop_replication_slot(
    cluster_id: str,
    slot_name: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Drop a replication slot."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Replication slots only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection to cluster")
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                # Check if slot exists and is active
                cur.execute(
                    "SELECT active, active_pid FROM pg_replication_slots WHERE slot_name = %s",
                    (slot_name,)
                )
                slot_info = cur.fetchone()
                
                if not slot_info:
                    raise HTTPException(status_code=404, detail=f"Replication slot '{slot_name}' not found")
                
                slot_dict = dict(slot_info)
                if slot_dict.get('active') and slot_dict.get('active_pid'):
                    raise HTTPException(
                        status_code=400,
                        detail=f"Cannot drop active replication slot '{slot_name}'. Please stop the replication first."
                    )
                
                # Drop the slot
                cur.execute("SELECT pg_drop_replication_slot(%s)", (slot_name,))
                
                return {
                    "success": True,
                    "slot_name": slot_name,
                    "message": f"Replication slot '{slot_name}' dropped successfully"
                }
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to drop replication slots")
    except Exception as e:
        logger.error(f"Error dropping replication slot: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to drop replication slot: {str(e)}")


@router.get("/{slot_name}/lag")
def get_slot_lag(
    cluster_id: str,
    slot_name: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get replication lag for a specific slot."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection to cluster")
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT 
                        slot_name,
                        restart_lsn,
                        confirmed_flush_lsn,
                        pg_current_wal_lsn() as current_lsn,
                        pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn) as lag_bytes,
                        pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) as lag_size
                    FROM pg_replication_slots
                    WHERE slot_name = %s
                """, (slot_name,))
                
                result = cur.fetchone()
                if not result:
                    raise HTTPException(status_code=404, detail=f"Replication slot '{slot_name}' not found")
                
                slot = dict(result)
                if slot.get('lag_bytes') is not None:
                    slot['lag_bytes'] = int(slot['lag_bytes']) if slot['lag_bytes'] else 0
                
                return slot
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting slot lag: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get slot lag: {str(e)}")













