"""
Lock Management & Deadlock Detection Router
Provides comprehensive lock monitoring, blocking detection, and deadlock resolution
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from pydantic import BaseModel
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import logging

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import get_cluster_connection_string, open_postgres

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/locks", tags=["lock-management"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class LockInfo(BaseModel):
    locktype: str
    database: str
    relation: Optional[str] = None
    page: Optional[int] = None
    tuple: Optional[int] = None
    virtualxid: Optional[str] = None
    transactionid: Optional[int] = None
    classid: Optional[int] = None
    objid: Optional[int] = None
    objsubid: Optional[int] = None
    virtualtransaction: str
    pid: int
    mode: str
    granted: bool
    fastpath: bool
    wait_start: Optional[str] = None
    wait_duration_ms: Optional[float] = None
    query: Optional[str] = None
    query_start: Optional[str] = None
    state: Optional[str] = None
    application_name: Optional[str] = None
    client_addr: Optional[str] = None
    username: Optional[str] = None


class BlockingChain(BaseModel):
    blocked_pid: int
    blocked_query: str
    blocked_username: str
    blocked_application: str
    blocking_pid: int
    blocking_query: str
    blocking_username: str
    blocking_application: str
    lock_mode: str
    wait_duration_ms: float
    lock_type: str


class DeadlockInfo(BaseModel):
    deadlock_time: str
    deadlock_pids: List[int]
    deadlock_queries: List[str]
    deadlock_locks: List[Dict[str, Any]]
    resolution_recommendation: str


class LockSummary(BaseModel):
    total_locks: int
    granted_locks: int
    waiting_locks: int
    blocking_chains: int
    deadlocks_detected: int
    lock_types: Dict[str, int]
    lock_modes: Dict[str, int]


@router.get("/list", response_model=List[LockInfo])
async def list_locks(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Filter by database"),
    locktype: Optional[str] = Query(None, description="Filter by lock type"),
    mode: Optional[str] = Query(None, description="Filter by lock mode"),
    granted_only: bool = Query(False, description="Show only granted locks"),
    waiting_only: bool = Query(False, description="Show only waiting locks"),
    db: Session = Depends(get_db)
):
    """List all current locks in the database."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Lock management only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # Use postgres database for lock queries
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                # Get locks with query information
                query = """
                    SELECT 
                        l.locktype,
                        l.database,
                        l.relation::regclass::text as relation,
                        l.page,
                        l.tuple,
                        l.virtualxid,
                        l.transactionid,
                        l.classid,
                        l.objid,
                        l.objsubid,
                        l.virtualtransaction,
                        l.pid,
                        l.mode,
                        l.granted,
                        l.fastpath,
                        CASE WHEN l.granted = false THEN now() - l.waitstart ELSE NULL END as wait_duration,
                        a.query,
                        a.query_start,
                        a.state,
                        a.application_name,
                        a.client_addr::text as client_addr,
                        a.usename as username
                    FROM pg_locks l
                    LEFT JOIN pg_stat_activity a ON l.pid = a.pid
                    WHERE 1=1
                """
                
                params = []
                
                if database:
                    cur.execute("SELECT oid FROM pg_database WHERE datname = %s", (database,))
                    db_row = cur.fetchone()
                    if db_row:
                        query += " AND l.database = %s"
                        params.append(db_row['oid'])
                
                if locktype:
                    query += " AND l.locktype = %s"
                    params.append(locktype)
                
                if mode:
                    query += " AND l.mode = %s"
                    params.append(mode)
                
                if granted_only:
                    query += " AND l.granted = true"
                
                if waiting_only:
                    query += " AND l.granted = false"
                
                query += " ORDER BY l.granted, l.waitstart NULLS LAST"
                
                cur.execute(query, params)
                locks = cur.fetchall()
                
                result = []
                for lock in locks:
                    wait_duration_ms = None
                    if lock['wait_duration']:
                        wait_duration_ms = lock['wait_duration'].total_seconds() * 1000
                    
                    result.append(LockInfo(
                        locktype=lock['locktype'] or '',
                        database=lock['database'] or '',
                        relation=lock['relation'],
                        page=lock['page'],
                        tuple=lock['tuple'],
                        virtualxid=lock['virtualxid'],
                        transactionid=lock['transactionid'],
                        classid=lock['classid'],
                        objid=lock['objid'],
                        objsubid=lock['objsubid'],
                        virtualtransaction=lock['virtualtransaction'] or '',
                        pid=lock['pid'],
                        mode=lock['mode'] or '',
                        granted=lock['granted'],
                        fastpath=lock['fastpath'],
                        wait_start=str(lock['waitstart']) if lock.get('waitstart') else None,
                        wait_duration_ms=wait_duration_ms,
                        query=lock['query'],
                        query_start=str(lock['query_start']) if lock.get('query_start') else None,
                        state=lock['state'],
                        application_name=lock['application_name'],
                        client_addr=lock['client_addr'],
                        username=lock['username']
                    ))
                
                return result
                
        finally:
            conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to list locks: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to list locks: {error_msg}")


@router.get("/blocking", response_model=List[BlockingChain])
async def get_blocking_chains(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Filter by database"),
    db: Session = Depends(get_db)
):
    """Get blocking query chains."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                query = """
                    SELECT 
                        blocked_locks.pid AS blocked_pid,
                        blocked_activity.usename AS blocked_username,
                        blocked_activity.application_name AS blocked_application,
                        blocking_locks.pid AS blocking_pid,
                        blocking_activity.usename AS blocking_username,
                        blocking_activity.application_name AS blocking_application,
                        blocked_activity.query AS blocked_query,
                        blocking_activity.query AS blocking_query,
                        blocked_locks.mode AS lock_mode,
                        blocked_locks.locktype AS lock_type,
                        now() - blocked_activity.query_start AS wait_duration
                    FROM pg_catalog.pg_locks blocked_locks
                    JOIN pg_catalog.pg_stat_activity blocked_activity ON blocked_activity.pid = blocked_locks.pid
                    JOIN pg_catalog.pg_locks blocking_locks 
                        ON blocking_locks.locktype = blocked_locks.locktype
                        AND blocking_locks.database IS NOT DISTINCT FROM blocked_locks.database
                        AND blocking_locks.relation IS NOT DISTINCT FROM blocked_locks.relation
                        AND blocking_locks.page IS NOT DISTINCT FROM blocked_locks.page
                        AND blocking_locks.tuple IS NOT DISTINCT FROM blocked_locks.tuple
                        AND blocking_locks.virtualxid IS NOT DISTINCT FROM blocked_locks.virtualxid
                        AND blocking_locks.transactionid IS NOT DISTINCT FROM blocked_locks.transactionid
                        AND blocking_locks.classid IS NOT DISTINCT FROM blocked_locks.classid
                        AND blocking_locks.objid IS NOT DISTINCT FROM blocked_locks.objid
                        AND blocking_locks.objsubid IS NOT DISTINCT FROM blocked_locks.objsubid
                        AND blocking_locks.pid != blocked_locks.pid
                    JOIN pg_catalog.pg_stat_activity blocking_activity ON blocking_activity.pid = blocking_locks.pid
                    WHERE NOT blocked_locks.granted
                """
                
                if database:
                    cur.execute("SELECT oid FROM pg_database WHERE datname = %s", (database,))
                    db_row = cur.fetchone()
                    if db_row:
                        query += " AND blocked_locks.database = %s"
                        params = [db_row['oid']]
                    else:
                        params = []
                else:
                    params = []
                
                query += " ORDER BY wait_duration DESC"
                
                cur.execute(query, params)
                blocking = cur.fetchall()
                
                result = []
                for block in blocking:
                    wait_duration_ms = block['wait_duration'].total_seconds() * 1000 if block['wait_duration'] else 0
                    
                    result.append(BlockingChain(
                        blocked_pid=block['blocked_pid'],
                        blocked_query=block['blocked_query'] or '',
                        blocked_username=block['blocked_username'] or '',
                        blocked_application=block['blocked_application'] or '',
                        blocking_pid=block['blocking_pid'],
                        blocking_query=block['blocking_query'] or '',
                        blocking_username=block['blocking_username'] or '',
                        blocking_application=block['blocking_application'] or '',
                        lock_mode=block['lock_mode'] or '',
                        wait_duration_ms=wait_duration_ms,
                        lock_type=block['lock_type'] or ''
                    ))
                
                return result
                
        finally:
            conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to get blocking chains: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to get blocking chains: {error_msg}")


@router.get("/deadlocks", response_model=List[DeadlockInfo])
async def detect_deadlocks(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Filter by database"),
    db: Session = Depends(get_db)
):
    """Detect potential deadlocks."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                # Check for circular blocking (potential deadlock)
                # This is a simplified detection - PostgreSQL logs actual deadlocks
                query = """
                    WITH RECURSIVE blocking_tree AS (
                        SELECT 
                            blocked.pid as blocked_pid,
                            blocking.pid as blocking_pid,
                            1 as depth,
                            ARRAY[blocked.pid, blocking.pid] as path
                        FROM pg_locks blocked
                        JOIN pg_locks blocking ON 
                            blocking.locktype = blocked.locktype
                            AND blocking.database IS NOT DISTINCT FROM blocked.database
                            AND blocking.relation IS NOT DISTINCT FROM blocked.relation
                            AND blocking.granted = true
                            AND NOT blocked.granted
                        WHERE blocked.pid != blocking.pid
                        
                        UNION ALL
                        
                        SELECT 
                            bt.blocked_pid,
                            blocking.pid,
                            bt.depth + 1,
                            bt.path || blocking.pid
                        FROM blocking_tree bt
                        JOIN pg_locks blocked ON blocked.pid = bt.blocking_pid
                        JOIN pg_locks blocking ON 
                            blocking.locktype = blocked.locktype
                            AND blocking.database IS NOT DISTINCT FROM blocked.database
                            AND blocking.relation IS NOT DISTINCT FROM blocked.relation
                            AND blocking.granted = true
                            AND NOT blocked.granted
                        WHERE blocking.pid != blocked.pid
                            AND blocking.pid = ANY(bt.path)  -- Circular reference detected
                            AND bt.depth < 10
                    )
                    SELECT DISTINCT
                        blocked_pid,
                        blocking_pid,
                        path
                    FROM blocking_tree
                    WHERE blocked_pid = ANY(path[2:])  -- Circular blocking detected
                """
                
                cur.execute(query)
                deadlocks = cur.fetchall()
                
                result = []
                for deadlock in deadlocks:
                    # Get queries for deadlocked PIDs
                    pids = deadlock['path'] if deadlock['path'] else []
                    if pids:
                        cur.execute("""
                            SELECT pid, query, usename, application_name
                            FROM pg_stat_activity
                            WHERE pid = ANY(%s)
                        """, (pids,))
                        queries = cur.fetchall()
                        
                        deadlock_pids = [q['pid'] for q in queries]
                        deadlock_queries = [q['query'] or '' for q in queries]
                        
                        result.append(DeadlockInfo(
                            deadlock_time=datetime.now(timezone.utc).isoformat(),
                            deadlock_pids=deadlock_pids,
                            deadlock_queries=deadlock_queries,
                            deadlock_locks=[],
                            resolution_recommendation=f"Kill one of the blocking processes (PIDs: {', '.join(map(str, deadlock_pids))}) to break the deadlock"
                        ))
                
                return result
                
        finally:
            conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to detect deadlocks: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to detect deadlocks: {error_msg}")


@router.get("/summary", response_model=LockSummary)
async def get_lock_summary(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Filter by database"),
    db: Session = Depends(get_db)
):
    """Get lock summary statistics."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        from collections import Counter
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                query = "SELECT locktype, mode, granted FROM pg_locks"
                params = []
                
                if database:
                    cur.execute("SELECT oid FROM pg_database WHERE datname = %s", (database,))
                    db_row = cur.fetchone()
                    if db_row:
                        query += " WHERE database = %s"
                        params.append(db_row['oid'])
                
                cur.execute(query, params)
                locks = cur.fetchall()
                
                total_locks = len(locks)
                granted_locks = sum(1 for l in locks if l['granted'])
                waiting_locks = total_locks - granted_locks
                
                lock_types = Counter(l['locktype'] for l in locks)
                lock_modes = Counter(l['mode'] for l in locks)
                
                # Get blocking chains count
                blocking_query = """
                    SELECT COUNT(DISTINCT blocked_locks.pid) as blocking_count
                    FROM pg_locks blocked_locks
                    JOIN pg_locks blocking_locks ON 
                        blocking_locks.locktype = blocked_locks.locktype
                        AND blocking_locks.database IS NOT DISTINCT FROM blocked_locks.database
                        AND blocking_locks.relation IS NOT DISTINCT FROM blocked_locks.relation
                        AND blocking_locks.granted = true
                        AND NOT blocked_locks.granted
                        AND blocking_locks.pid != blocked_locks.pid
                """
                
                if database:
                    cur.execute("SELECT oid FROM pg_database WHERE datname = %s", (database,))
                    db_row = cur.fetchone()
                    if db_row:
                        blocking_query += " WHERE blocked_locks.database = %s"
                        cur.execute(blocking_query, (db_row['oid'],))
                    else:
                        cur.execute(blocking_query)
                else:
                    cur.execute(blocking_query)
                
                blocking_row = cur.fetchone()
                blocking_chains = blocking_row['blocking_count'] if blocking_row else 0
                
                # Get deadlocks (simplified - check for circular blocking)
                deadlocks = 0  # Would need more complex query for actual deadlock detection
                
                return LockSummary(
                    total_locks=total_locks,
                    granted_locks=granted_locks,
                    waiting_locks=waiting_locks,
                    blocking_chains=blocking_chains,
                    deadlocks_detected=deadlocks,
                    lock_types=dict(lock_types),
                    lock_modes=dict(lock_modes)
                )
                
        finally:
            conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to get lock summary: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to get lock summary: {error_msg}")


@router.post("/kill")
async def kill_query(
    cluster_id: str,
    pid: int = Body(..., embed=True),
    terminate: bool = Body(False, embed=True, description="Use TERMINATE instead of CANCEL"),
    db: Session = Depends(get_db)
):
    """Kill a query/process by PID."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=8)
        
        try:
            with conn.cursor() as cur:
                if terminate:
                    sql = f"SELECT pg_terminate_backend({pid})"
                    action = "terminated"
                else:
                    sql = f"SELECT pg_cancel_backend({pid})"
                    action = "cancelled"
                
                cur.execute(sql)
                result = cur.fetchone()
                conn.commit()
                
                if result and result[0]:
                    return {
                        "success": True,
                        "message": f"Query/process {pid} {action} successfully"
                    }
                else:
                    raise HTTPException(status_code=400, detail=f"Failed to {action} process {pid}. Process may not exist or may have already finished.")
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to kill query: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to kill query: {error_msg}")


