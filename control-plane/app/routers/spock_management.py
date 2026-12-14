"""
Spock Replication Management API for pgedge clusters
"""
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import logging
from psycopg import connect
from psycopg.rows import dict_row

from ..database import SessionLocal
from ..models import Cluster

logger = logging.getLogger(__name__)


class PostgresConnection:
    """Simple PostgreSQL connection wrapper for Spock management"""
    
    def __init__(self, host: str, port: int, user: str, password: str, database: str):
        self.conn_string = f"host={host} port={port} user={user} password={password} dbname={database}"
        self.conn = None
    
    def execute_query(self, query: str) -> List[Dict[str, Any]]:
        """Execute a query and return results as list of dicts"""
        try:
            with connect(self.conn_string, row_factory=dict_row) as conn:
                with conn.cursor() as cur:
                    cur.execute(query)
                    if cur.description:
                        return [dict(row) for row in cur.fetchall()]
                    conn.commit()
                    return []
        except Exception as e:
            logger.error(f"Query execution failed: {e}")
            raise
    
    def close(self):
        """Close connection (no-op for context manager approach)"""
        pass

router = APIRouter(prefix="/clusters/{cluster_id}/spock", tags=["spock"])


class TableToReplicationSet(BaseModel):
    schema_name: str = "public"
    table_name: str
    replication_set: str = "default"
    synchronize_data: bool = True
    database: Optional[str] = "postgres"


class DDLReplicationConfig(BaseModel):
    replication_set: str = "default"
    ddl_filter: str = "{all}"  # or specific like {create, alter, drop}


class CreateReplicationSetRequest(BaseModel):
    set_name: str
    replicate_insert: bool = True
    replicate_update: bool = True
    replicate_delete: bool = True
    replicate_truncate: bool = True


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_cluster_connection_info(cluster_id: str, db, database: Optional[str] = None) -> Dict[str, Any]:
    """Get connection info for a pgedge cluster. database override defaults to postgres."""
    from ..models import Node, Job
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if this is a pgedge cluster
    topology = cluster.topology or ""
    if topology.lower() != "master-master":
        raise HTTPException(
            status_code=400, 
            detail="Spock management is only available for master-master (pgedge) clusters"
        )
    
    # Get nodes from database
    nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    if not nodes:
        raise HTTPException(status_code=400, detail="No nodes found in cluster")
    
    # Get primary node (first node or node with primary/master role)
    primary_node = None
    for node in nodes:
        if getattr(node, 'role', '') in ('primary', 'master', 'leader'):
            primary_node = getattr(node, 'host', None) or getattr(node, 'ip', None)
            break
    if not primary_node:
        primary_node = getattr(nodes[0], 'host', None) or getattr(nodes[0], 'ip', None)
    
    # Get credentials from labels or config
    labels = cluster.labels or {}
    password = labels.get("postgres_password", "")
    
    # Try to get from provisioning job if not in labels
    if not password:
        job = db.query(Job).filter(
            Job.cluster_id == cluster_id,
            Job.type.in_(["provision", "provision_cluster"])
        ).order_by(Job.created_at.desc()).first()
        
        if job and job.payload:
            # Try multiple locations for the password
            password = job.payload.get("postgres_password", "")
            if not password:
                node_config = job.payload.get("node_config", {})
                password = node_config.get("db_password", "")
    
    # Convert Node objects to dicts for easier handling
    nodes_list = []
    default_port = 5432
    for node in nodes:
        node_port = getattr(node, 'port', None) or default_port
        if default_port == 5432 and node_port:
            default_port = node_port  # Use first node's port as default
        nodes_list.append({
            "host": getattr(node, 'host', None),
            "ip": getattr(node, 'ip', None),
            "role": getattr(node, 'role', 'master'),
            "port": node_port,
        })
    
    return {
        "host": primary_node,
        "port": default_port,
        "user": "postgres",
        "password": password,
        "database": database if database else "postgres",
        "nodes": nodes_list
    }


@router.get("/databases")
async def list_databases(cluster_id: str, db=Depends(get_db)):
    """List databases on the cluster (for choosing which DB to manage replication for)."""
    conn_info = get_cluster_connection_info(cluster_id, db)
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database="postgres"
        )
        # Exclude system/template DBs; only user-created and postgres
        rows = manager.execute_query(
            "SELECT datname FROM pg_database WHERE NOT datistemplate ORDER BY datname"
        )
        manager.close()
        names = [r["datname"] for r in rows] if rows else ["postgres"]
        return {"databases": names}
    except Exception as e:
        logger.error(f"Failed to list databases: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to list databases: {str(e)}")


@router.get("/status")
async def get_spock_status(cluster_id: str, db=Depends(get_db)):
    """Get overall Spock replication status"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=conn_info["database"]
        )
        
        # Get nodes
        nodes_query = "SELECT node_id, node_name, location, country FROM spock.node ORDER BY node_name"
        nodes = manager.execute_query(nodes_query)
        
        # Get subscriptions
        subs_query = """
            SELECT 
                sub_id, sub_name, sub_enabled,
                sub_slot_name, sub_replication_sets
            FROM spock.subscription
            ORDER BY sub_name
        """
        subscriptions = manager.execute_query(subs_query)
        
        # Get replication sets
        repsets_query = """
            SELECT 
                set_id, set_nodeid, set_name,
                replicate_insert, replicate_update, 
                replicate_delete, replicate_truncate
            FROM spock.replication_set
            ORDER BY set_name
        """
        replication_sets = manager.execute_query(repsets_query)
        
        # Get tables in replication sets
        tables_query = """
            SELECT 
                rs.set_name,
                n.nspname as schema_name,
                c.relname as table_name
            FROM spock.replication_set rs
            JOIN spock.replication_set_table rst ON rs.set_id = rst.set_id
            JOIN pg_class c ON rst.set_reloid = c.oid
            JOIN pg_namespace n ON c.relnamespace = n.oid
            ORDER BY rs.set_name, n.nspname, c.relname
        """
        try:
            tables_in_sets = manager.execute_query(tables_query)
        except:
            tables_in_sets = []
        
        # Get subscription status (lag info)
        sub_status_query = """
            SELECT 
                sub_name,
                status,
                received_lsn,
                latest_end_lsn
            FROM spock.subscription_status
        """
        try:
            sub_status = manager.execute_query(sub_status_query)
        except:
            sub_status = []
        
        manager.close()
        
        return {
            "nodes": nodes,
            "subscriptions": subscriptions,
            "subscription_status": sub_status,
            "replication_sets": replication_sets,
            "tables_in_replication_sets": tables_in_sets,
            "cluster_nodes": conn_info["nodes"]
        }
        
    except Exception as e:
        logger.error(f"Failed to get Spock status: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get Spock status: {str(e)}")


@router.get("/tables")
async def get_available_tables(cluster_id: str, database: str = "postgres", db=Depends(get_db)):
    """Get list of tables that can be added to replication sets"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=database
        )
        
        # Get all user tables
        tables_query = """
            SELECT 
                n.nspname as schema_name,
                c.relname as table_name,
                pg_size_pretty(pg_relation_size(c.oid)) as size,
                COALESCE(
                    (SELECT string_agg(rs.set_name, ', ')
                     FROM spock.replication_set rs
                     JOIN spock.replication_set_table rst ON rs.set_id = rst.set_id
                     WHERE rst.set_reloid = c.oid),
                    ''
                ) as in_replication_sets
            FROM pg_class c
            JOIN pg_namespace n ON c.relnamespace = n.oid
            WHERE c.relkind = 'r'
              AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'spock', 'pg_toast')
            ORDER BY n.nspname, c.relname
        """
        tables = manager.execute_query(tables_query)
        manager.close()
        
        return {"tables": tables}
        
    except Exception as e:
        logger.error(f"Failed to get available tables: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get available tables: {str(e)}")


@router.post("/tables")
async def tables_action(cluster_id: str, body: Dict[str, Any], db=Depends(get_db)):
    """Unified endpoint: action 'add' or 'remove' with optional database (for UI)."""
    action = body.get("action")
    if action == "add":
        req = TableToReplicationSet(
            schema_name=body.get("schema_name", "public"),
            table_name=body.get("table_name", ""),
            replication_set=body.get("replication_set", "default"),
            synchronize_data=body.get("synchronize_data", True),
            database=body.get("database", "postgres"),
        )
        return await add_table_to_replication_set(cluster_id, req, db)
    if action == "remove":
        req = TableToReplicationSet(
            schema_name=body.get("schema_name", "public"),
            table_name=body.get("table_name", ""),
            replication_set=body.get("replication_set", "default"),
            synchronize_data=body.get("synchronize_data", True),
            database=body.get("database", "postgres"),
        )
        return await remove_table_from_replication_set(cluster_id, req, db)
    raise HTTPException(status_code=400, detail="action must be 'add' or 'remove'")


@router.post("/replication-sets")
async def create_replication_set(
    cluster_id: str, 
    request: CreateReplicationSetRequest,
    db=Depends(get_db)
):
    """Create a new replication set"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=conn_info["database"]
        )
        
        create_query = f"""
            SELECT spock.repset_create(
                set_name := '{request.set_name}',
                replicate_insert := {str(request.replicate_insert).lower()},
                replicate_update := {str(request.replicate_update).lower()},
                replicate_delete := {str(request.replicate_delete).lower()},
                replicate_truncate := {str(request.replicate_truncate).lower()}
            )
        """
        manager.execute_query(create_query)
        manager.close()
        
        return {"message": f"Replication set '{request.set_name}' created successfully"}
        
    except Exception as e:
        logger.error(f"Failed to create replication set: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to create replication set: {str(e)}")


@router.post("/tables/add")
async def add_table_to_replication_set(
    cluster_id: str,
    request: TableToReplicationSet,
    db=Depends(get_db)
):
    """Add a table to a replication set (per database)."""
    db_name = request.database or "postgres"
    conn_info = get_cluster_connection_info(cluster_id, db, database=db_name)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=conn_info["database"]
        )
        
        # Add table to replication set
        add_query = f"""
            SELECT spock.repset_add_table(
                set_name := '{request.replication_set}',
                relation := '{request.schema_name}.{request.table_name}',
                synchronize_data := {str(request.synchronize_data).lower()}
            )
        """
        manager.execute_query(add_query)
        manager.close()
        
        return {
            "message": f"Table '{request.schema_name}.{request.table_name}' added to replication set '{request.replication_set}'"
        }
        
    except Exception as e:
        logger.error(f"Failed to add table to replication set: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to add table to replication set: {str(e)}")


@router.post("/tables/remove")
async def remove_table_from_replication_set(
    cluster_id: str,
    request: TableToReplicationSet,
    db=Depends(get_db)
):
    """Remove a table from a replication set (per database)."""
    db_name = request.database or "postgres"
    conn_info = get_cluster_connection_info(cluster_id, db, database=db_name)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=conn_info["database"]
        )
        
        remove_query = f"""
            SELECT spock.repset_remove_table(
                set_name := '{request.replication_set}',
                relation := '{request.schema_name}.{request.table_name}'
            )
        """
        manager.execute_query(remove_query)
        manager.close()
        
        return {
            "message": f"Table '{request.schema_name}.{request.table_name}' removed from replication set '{request.replication_set}'"
        }
        
    except Exception as e:
        logger.error(f"Failed to remove table from replication set: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to remove table from replication set: {str(e)}")


@router.post("/ddl/enable")
async def enable_ddl_replication(
    cluster_id: str,
    request: DDLReplicationConfig,
    db=Depends(get_db)
):
    """Enable DDL replication for a replication set"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=conn_info["database"]
        )
        
        # Enable DDL replication
        ddl_query = f"""
            SELECT spock.repset_add_ddl(
                set_name := '{request.replication_set}',
                ddl_filter := '{request.ddl_filter}',
                relation := NULL
            )
        """
        manager.execute_query(ddl_query)
        manager.close()
        
        return {
            "message": f"DDL replication enabled for replication set '{request.replication_set}'"
        }
        
    except Exception as e:
        logger.error(f"Failed to enable DDL replication: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to enable DDL replication: {str(e)}")


@router.get("/node-status/{node_ip}")
async def get_node_spock_status(cluster_id: str, node_ip: str, db=Depends(get_db)):
    """Get Spock status for a specific node"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    # Get password from cluster info
    password = conn_info["password"]
    
    try:
        manager = PostgresConnection(
            host=node_ip,
            port=conn_info["port"],
            user=conn_info["user"],
            password=password,
            database=conn_info["database"]
        )
        
        # Get local node info
        local_node_query = "SELECT * FROM spock.node_info()"
        try:
            local_node = manager.execute_query(local_node_query)
        except:
            local_node = []
        
        # Get all nodes visible from this node
        nodes_query = "SELECT node_id, node_name FROM spock.node ORDER BY node_name"
        nodes = manager.execute_query(nodes_query)
        
        # Get subscriptions on this node
        subs_query = """
            SELECT 
                sub_name, sub_enabled, sub_slot_name
            FROM spock.subscription
        """
        subscriptions = manager.execute_query(subs_query)
        
        # Get replication lag
        lag_query = """
            SELECT 
                application_name,
                state,
                sent_lsn,
                write_lsn,
                flush_lsn,
                replay_lsn,
                pg_size_pretty(pg_wal_lsn_diff(sent_lsn, replay_lsn)) as replication_lag
            FROM pg_stat_replication
        """
        try:
            replication_lag = manager.execute_query(lag_query)
        except:
            replication_lag = []
        
        manager.close()
        
        return {
            "node_ip": node_ip,
            "local_node": local_node,
            "visible_nodes": nodes,
            "subscriptions": subscriptions,
            "replication_lag": replication_lag
        }
        
    except Exception as e:
        logger.error(f"Failed to get node Spock status: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get node Spock status: {str(e)}")


@router.post("/sync-table")
async def sync_table_data(
    cluster_id: str,
    request: TableToReplicationSet,
    db=Depends(get_db)
):
    """Resynchronize table data across nodes"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=conn_info["database"]
        )
        
        # Resync table
        sync_query = f"""
            SELECT spock.synchronize_table(
                relation := '{request.schema_name}.{request.table_name}'
            )
        """
        try:
            manager.execute_query(sync_query)
            message = f"Table '{request.schema_name}.{request.table_name}' synchronization initiated"
        except Exception as e:
            # Alternative: use repset_add_table with synchronize_data
            message = f"Direct sync not available. Consider removing and re-adding table to replication set with synchronize_data=true"
        
        manager.close()
        
        return {"message": message}
        
    except Exception as e:
        logger.error(f"Failed to sync table: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to sync table: {str(e)}")


# ============================================================================
# CONFLICT DETECTION & RESOLUTION
# ============================================================================

@router.get("/conflicts")
async def get_conflicts(
    cluster_id: str, 
    limit: int = 100,
    db=Depends(get_db)
):
    """Get conflict statistics and recent conflicts"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    nodes = conn_info["nodes"]
    password = conn_info["password"]
    
    all_conflicts = []
    conflict_stats = {
        "total": 0,
        "by_type": {},
        "by_table": {},
        "by_node": {}
    }
    
    for node in nodes:
        node_ip = node.get("host") or node.get("ip")
        if node.get("role") in ["pgbouncer", "pooler"]:
            continue
            
        try:
            manager = PostgresConnection(
                host=node_ip,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=conn_info["database"]
            )
            
            # Try to get conflicts from spock.resolutions table (if exists)
            conflicts_query = f"""
                SELECT 
                    conflict_id,
                    conflict_type,
                    conflict_resolution,
                    nspname as schema_name,
                    relname as table_name,
                    local_tuple,
                    remote_tuple,
                    local_xact_id,
                    remote_xact_id,
                    conflict_time,
                    sub_name
                FROM spock.resolutions
                ORDER BY conflict_time DESC
                LIMIT {limit}
            """
            try:
                node_conflicts = manager.execute_query(conflicts_query)
                for c in node_conflicts:
                    c["source_node"] = node_ip
                    all_conflicts.append(c)
                    
                    # Update stats
                    conflict_stats["total"] += 1
                    ct = c.get("conflict_type", "unknown")
                    conflict_stats["by_type"][ct] = conflict_stats["by_type"].get(ct, 0) + 1
                    
                    table_name = f"{c.get('schema_name', 'public')}.{c.get('table_name', 'unknown')}"
                    conflict_stats["by_table"][table_name] = conflict_stats["by_table"].get(table_name, 0) + 1
                    
                    conflict_stats["by_node"][node_ip] = conflict_stats["by_node"].get(node_ip, 0) + 1
            except Exception as e:
                # spock.resolutions might not exist, try alternative
                logger.debug(f"Could not query spock.resolutions on {node_ip}: {e}")
            
            # Get conflict handlers (resolution strategies)
            handlers_query = """
                SELECT * FROM spock.conflict_handlers
            """
            try:
                handlers = manager.execute_query(handlers_query)
            except:
                handlers = []
            
            manager.close()
            
        except Exception as e:
            logger.error(f"Failed to get conflicts from {node_ip}: {e}")
    
    # Sort conflicts by time
    all_conflicts.sort(key=lambda x: x.get("conflict_time", ""), reverse=True)
    
    return {
        "statistics": conflict_stats,
        "recent_conflicts": all_conflicts[:limit],
        "conflict_handlers": handlers if 'handlers' in dir() else []
    }


@router.post("/conflicts/resolve")
async def resolve_conflict(
    cluster_id: str,
    conflict_id: str,
    resolution: str,  # "local_wins", "remote_wins", "skip", "custom"
    db=Depends(get_db)
):
    """Manually resolve a conflict"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=conn_info["database"]
        )
        
        # Update conflict resolution
        resolve_query = f"""
            UPDATE spock.resolutions 
            SET conflict_resolution = '{resolution}'
            WHERE conflict_id = '{conflict_id}'
        """
        manager.execute_query(resolve_query)
        manager.close()
        
        return {"message": f"Conflict {conflict_id} resolved with strategy: {resolution}"}
        
    except Exception as e:
        logger.error(f"Failed to resolve conflict: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to resolve conflict: {str(e)}")


@router.post("/conflicts/configure-handler")
async def configure_conflict_handler(
    cluster_id: str,
    table_name: str,
    conflict_type: str,  # "insert_insert", "update_update", "delete_update", etc.
    resolution_strategy: str,  # "error", "skip", "last_update_wins", "first_update_wins", "apply_remote"
    db=Depends(get_db)
):
    """Configure a conflict resolution handler for a table"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=conn_info["database"]
        )
        
        # Create or update conflict handler
        handler_query = f"""
            SELECT spock.conflict_handler_create(
                reloid := '{table_name}'::regclass,
                conflict_type := '{conflict_type}',
                handler := '{resolution_strategy}'
            )
        """
        try:
            manager.execute_query(handler_query)
        except Exception as e:
            # Alternative: try without spock function
            logger.warning(f"Could not create conflict handler: {e}")
        
        manager.close()
        
        return {
            "message": f"Conflict handler configured for {table_name}: {conflict_type} -> {resolution_strategy}"
        }
        
    except Exception as e:
        logger.error(f"Failed to configure conflict handler: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to configure conflict handler: {str(e)}")


# ============================================================================
# REPLICATION LAG DASHBOARD
# ============================================================================

@router.get("/lag")
async def get_replication_lag(cluster_id: str, db=Depends(get_db)):
    """Get replication lag between all node pairs"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    nodes = conn_info["nodes"]
    password = conn_info["password"]
    
    lag_matrix = []
    lag_summary = {
        "max_lag_bytes": 0,
        "max_lag_readable": "0 bytes",
        "avg_lag_bytes": 0,
        "nodes_with_lag": 0,
        "total_nodes": 0
    }
    
    for node in nodes:
        node_ip = node.get("host") or node.get("ip")
        if node.get("role") in ["pgbouncer", "pooler"]:
            continue
            
        lag_summary["total_nodes"] += 1
        
        try:
            manager = PostgresConnection(
                host=node_ip,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=conn_info["database"]
            )
            
            # Get outbound replication status (this node sending to others)
            outbound_query = """
                SELECT 
                    application_name,
                    client_addr,
                    state,
                    sent_lsn,
                    write_lsn,
                    flush_lsn,
                    replay_lsn,
                    pg_wal_lsn_diff(sent_lsn, replay_lsn) as lag_bytes,
                    pg_size_pretty(pg_wal_lsn_diff(sent_lsn, replay_lsn)) as lag_readable,
                    sync_state,
                    reply_time
                FROM pg_stat_replication
                WHERE application_name LIKE 'spk_%' OR application_name LIKE 'sub_%'
            """
            outbound = manager.execute_query(outbound_query)
            
            for rep in outbound:
                lag_bytes = rep.get("lag_bytes", 0) or 0
                if lag_bytes > lag_summary["max_lag_bytes"]:
                    lag_summary["max_lag_bytes"] = lag_bytes
                    lag_summary["max_lag_readable"] = rep.get("lag_readable", "0 bytes")
                if lag_bytes > 0:
                    lag_summary["nodes_with_lag"] += 1
                    
                lag_matrix.append({
                    "source_node": node_ip,
                    "target_node": rep.get("client_addr"),
                    "application_name": rep.get("application_name"),
                    "state": rep.get("state"),
                    "lag_bytes": lag_bytes,
                    "lag_readable": rep.get("lag_readable"),
                    "sent_lsn": rep.get("sent_lsn"),
                    "replay_lsn": rep.get("replay_lsn"),
                    "sync_state": rep.get("sync_state"),
                    "last_reply": str(rep.get("reply_time")) if rep.get("reply_time") else None
                })
            
            # Get inbound subscription status (this node receiving from others)
            inbound_query = """
                SELECT 
                    sub_name,
                    status,
                    received_lsn,
                    latest_end_lsn,
                    last_msg_send_time,
                    last_msg_receipt_time
                FROM spock.subscription_status
            """
            try:
                inbound = manager.execute_query(inbound_query)
                for sub in inbound:
                    lag_matrix.append({
                        "source_node": "remote",
                        "target_node": node_ip,
                        "application_name": sub.get("sub_name"),
                        "state": sub.get("status"),
                        "received_lsn": sub.get("received_lsn"),
                        "latest_end_lsn": sub.get("latest_end_lsn"),
                        "last_send_time": str(sub.get("last_msg_send_time")) if sub.get("last_msg_send_time") else None,
                        "last_receive_time": str(sub.get("last_msg_receipt_time")) if sub.get("last_msg_receipt_time") else None
                    })
            except:
                pass
            
            manager.close()
            
        except Exception as e:
            logger.error(f"Failed to get lag info from {node_ip}: {e}")
            lag_matrix.append({
                "source_node": node_ip,
                "target_node": "unknown",
                "state": "error",
                "error": str(e)
            })
    
    # Calculate average
    if lag_summary["nodes_with_lag"] > 0:
        total_lag = sum(l.get("lag_bytes", 0) or 0 for l in lag_matrix if l.get("lag_bytes"))
        lag_summary["avg_lag_bytes"] = total_lag // lag_summary["nodes_with_lag"]
    
    return {
        "summary": lag_summary,
        "lag_matrix": lag_matrix
    }


@router.get("/lag/history")
async def get_lag_history(
    cluster_id: str,
    hours: int = 24,
    db=Depends(get_db)
):
    """Get replication lag history (requires pg_stat_statements or similar)"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=conn_info["database"]
        )
        
        # Try to get historical lag from a custom table if exists
        history_query = f"""
            SELECT 
                recorded_at,
                source_node,
                target_node,
                lag_bytes,
                lag_readable
            FROM spock_lag_history
            WHERE recorded_at > NOW() - INTERVAL '{hours} hours'
            ORDER BY recorded_at DESC
            LIMIT 1000
        """
        try:
            history = manager.execute_query(history_query)
        except:
            # Table doesn't exist, return empty with suggestion
            history = []
        
        manager.close()
        
        return {
            "history": history,
            "note": "For historical lag tracking, consider setting up a cron job to record lag data periodically."
        }
        
    except Exception as e:
        logger.error(f"Failed to get lag history: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get lag history: {str(e)}")


# ============================================================================
# TABLE SYNC STATUS
# ============================================================================

@router.get("/table-sync")
async def get_table_sync_status(
    cluster_id: str,
    database: str = "postgres",
    schema_name: str = "public",
    db=Depends(get_db)
):
    """Get synchronization status for tables across all nodes"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    nodes = conn_info["nodes"]
    password = conn_info["password"]
    
    # First, get list of tables in replication
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=password,
            database=database
        )
        
        # Get tables in replication sets
        rep_tables_query = f"""
            SELECT DISTINCT
                n.nspname as schema_name,
                c.relname as table_name
            FROM spock.replication_set_table rst
            JOIN pg_class c ON rst.set_reloid = c.oid
            JOIN pg_namespace n ON c.relnamespace = n.oid
            WHERE n.nspname = '{schema_name}'
            ORDER BY c.relname
        """
        try:
            replicated_tables = manager.execute_query(rep_tables_query)
        except:
            # Fallback: get all user tables
            rep_tables_query = f"""
                SELECT 
                    n.nspname as schema_name,
                    c.relname as table_name
                FROM pg_class c
                JOIN pg_namespace n ON c.relnamespace = n.oid
                WHERE c.relkind = 'r' 
                  AND n.nspname = '{schema_name}'
                  AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'spock')
                ORDER BY c.relname
            """
            replicated_tables = manager.execute_query(rep_tables_query)
        
        manager.close()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get table list: {str(e)}")
    
    # Now get row counts from each node
    table_sync_status = []
    
    for table in replicated_tables:
        table_name = f"{table['schema_name']}.{table['table_name']}"
        table_status = {
            "schema_name": table['schema_name'],
            "table_name": table['table_name'],
            "full_name": table_name,
            "node_counts": {},
            "is_synced": True,
            "max_diff": 0,
            "max_count": 0,
            "min_count": float('inf')
        }
        
        for node in nodes:
            node_ip = node.get("host") or node.get("ip")
            if node.get("role") in ["pgbouncer", "pooler"]:
                continue
                
            try:
                manager = PostgresConnection(
                    host=node_ip,
                    port=conn_info["port"],
                    user=conn_info["user"],
                    password=password,
                    database=database
                )
                
                count_query = f"SELECT COUNT(*) as count FROM {table_name}"
                result = manager.execute_query(count_query)
                count = result[0]["count"] if result else 0
                
                # Get last update time if available
                try:
                    time_query = f"""
                        SELECT MAX(xmin::text::bigint) as last_xid
                        FROM {table_name}
                    """
                    time_result = manager.execute_query(time_query)
                    last_xid = time_result[0]["last_xid"] if time_result else None
                except:
                    last_xid = None
                
                table_status["node_counts"][node_ip] = {
                    "count": count,
                    "last_xid": last_xid
                }
                
                if count > table_status["max_count"]:
                    table_status["max_count"] = count
                if count < table_status["min_count"]:
                    table_status["min_count"] = count
                
                manager.close()
                
            except Exception as e:
                table_status["node_counts"][node_ip] = {
                    "count": None,
                    "error": str(e)
                }
        
        # Calculate sync status
        if table_status["min_count"] != float('inf'):
            table_status["max_diff"] = table_status["max_count"] - table_status["min_count"]
            table_status["is_synced"] = table_status["max_diff"] == 0
        else:
            table_status["min_count"] = 0
            table_status["is_synced"] = False
        
        table_sync_status.append(table_status)
    
    # Calculate summary
    total_tables = len(table_sync_status)
    synced_tables = sum(1 for t in table_sync_status if t["is_synced"])
    out_of_sync = total_tables - synced_tables
    
    return {
        "summary": {
            "total_tables": total_tables,
            "synced_tables": synced_tables,
            "out_of_sync_tables": out_of_sync,
            "sync_percentage": round(synced_tables / total_tables * 100, 2) if total_tables > 0 else 100
        },
        "tables": table_sync_status,
        "nodes": [n.get("host") or n.get("ip") for n in nodes if n.get("role") not in ["pgbouncer", "pooler"]]
    }


@router.post("/table-sync/resync")
async def resync_table(
    cluster_id: str,
    schema_name: str,
    table_name: str,
    source_node: str,
    target_nodes: List[str],
    db=Depends(get_db)
):
    """Resynchronize a table from source node to target nodes"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    password = conn_info["password"]
    
    results = []
    
    for target in target_nodes:
        try:
            # Connect to target node and resync
            manager = PostgresConnection(
                host=target,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=conn_info["database"]
            )
            
            # Find the subscription from source
            sub_query = f"""
                SELECT sub_name FROM spock.subscription
                WHERE sub_slot_name LIKE '%{source_node.replace('.', '_')}%'
                   OR sub_name LIKE '%{source_node.replace('.', '_')}%'
                LIMIT 1
            """
            sub_result = manager.execute_query(sub_query)
            
            if sub_result:
                sub_name = sub_result[0]["sub_name"]
                
                # Resync the specific table
                resync_query = f"""
                    SELECT spock.alter_subscription_resynchronize_table(
                        subscription_name := '{sub_name}',
                        relation := '{schema_name}.{table_name}'
                    )
                """
                try:
                    manager.execute_query(resync_query)
                    results.append({
                        "target_node": target,
                        "status": "success",
                        "message": f"Resync initiated for {schema_name}.{table_name}"
                    })
                except Exception as e:
                    results.append({
                        "target_node": target,
                        "status": "error",
                        "message": str(e)
                    })
            else:
                results.append({
                    "target_node": target,
                    "status": "error",
                    "message": f"No subscription found from {source_node}"
                })
            
            manager.close()
            
        except Exception as e:
            results.append({
                "target_node": target,
                "status": "error",
                "message": str(e)
            })
    
    return {
        "table": f"{schema_name}.{table_name}",
        "source_node": source_node,
        "results": results
    }


@router.get("/health")
async def get_replication_health(cluster_id: str, db=Depends(get_db)):
    """Get overall replication health across all nodes"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    nodes = conn_info["nodes"]
    password = conn_info["password"]
    
    health_results = []
    
    for node in nodes:
        node_ip = node.get("host") or node.get("ip")
        node_role = node.get("role", "master")
        
        # Skip pgbouncer nodes
        if node_role in ["pgbouncer", "pooler"]:
            continue
        
        try:
            manager = PostgresConnection(
                host=node_ip,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=conn_info["database"]
            )
            
            # Check if spock extension exists
            ext_query = "SELECT extversion FROM pg_extension WHERE extname = 'spock'"
            ext_result = manager.execute_query(ext_query)
            spock_version = ext_result[0]["extversion"] if ext_result else None
            
            # Count subscriptions
            sub_count_query = "SELECT COUNT(*) as count FROM spock.subscription WHERE sub_enabled = true"
            sub_result = manager.execute_query(sub_count_query)
            active_subs = sub_result[0]["count"] if sub_result else 0
            
            # Check for any subscription errors
            sub_status_query = """
                SELECT COUNT(*) as count 
                FROM spock.subscription_status 
                WHERE status != 'replicating' AND status != 'initializing'
            """
            try:
                status_result = manager.execute_query(sub_status_query)
                problem_subs = status_result[0]["count"] if status_result else 0
            except:
                problem_subs = 0
            
            # Check if node is in recovery (read-only)
            recovery_query = "SELECT pg_is_in_recovery() as in_recovery"
            recovery_result = manager.execute_query(recovery_query)
            is_read_only = recovery_result[0]["in_recovery"] if recovery_result else False
            
            manager.close()
            
            health_results.append({
                "node_ip": node_ip,
                "role": node_role,
                "status": "healthy" if spock_version and active_subs > 0 and problem_subs == 0 else "warning",
                "spock_version": spock_version,
                "active_subscriptions": active_subs,
                "problem_subscriptions": problem_subs,
                "is_read_only": is_read_only,
                "error": None
            })
            
        except Exception as e:
            health_results.append({
                "node_ip": node_ip,
                "role": node_role,
                "status": "error",
                "spock_version": None,
                "active_subscriptions": 0,
                "problem_subscriptions": 0,
                "is_read_only": None,
                "error": str(e)
            })
    
    # Calculate overall health
    all_healthy = all(r["status"] == "healthy" for r in health_results)
    any_error = any(r["status"] == "error" for r in health_results)
    
    return {
        "overall_status": "healthy" if all_healthy else ("error" if any_error else "warning"),
        "nodes": health_results
    }


# ============================================================================
# SEQUENCE MANAGEMENT
# ============================================================================

class SequenceConfig(BaseModel):
    schema_name: str = "public"
    sequence_name: str
    increment_by: int = 1
    start_value: int = 1
    node_offset: int = 0  # Each node gets different offset


@router.get("/sequences")
async def get_sequences(
    cluster_id: str,
    database: str = "postgres",
    schema_name: str = "public",
    db=Depends(get_db)
):
    """Get all sequences and their configurations across nodes"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    nodes = conn_info["nodes"]
    password = conn_info["password"]
    
    sequences_by_node = {}
    all_sequences = set()
    
    for node in nodes:
        node_ip = node.get("host") or node.get("ip")
        if node.get("role") in ["pgbouncer", "pooler"]:
            continue
            
        try:
            manager = PostgresConnection(
                host=node_ip,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=database
            )
            
            # Get all sequences
            seq_query = f"""
                SELECT 
                    n.nspname as schema_name,
                    c.relname as sequence_name,
                    pg_catalog.pg_get_userbyid(c.relowner) as owner,
                    s.seqstart as start_value,
                    s.seqincrement as increment_by,
                    s.seqmin as min_value,
                    s.seqmax as max_value,
                    s.seqcache as cache_value,
                    s.seqcycle as is_cycled
                FROM pg_class c
                JOIN pg_namespace n ON c.relnamespace = n.oid
                JOIN pg_sequence s ON c.oid = s.seqrelid
                WHERE c.relkind = 'S'
                  AND n.nspname = '{schema_name}'
                ORDER BY n.nspname, c.relname
            """
            sequences = manager.execute_query(seq_query)
            
            # Get current values for each sequence
            for seq in sequences:
                seq_full_name = f"{seq['schema_name']}.{seq['sequence_name']}"
                all_sequences.add(seq_full_name)
                
                try:
                    curr_query = f"SELECT last_value, is_called FROM {seq_full_name}"
                    curr_result = manager.execute_query(curr_query)
                    if curr_result:
                        seq["last_value"] = curr_result[0]["last_value"]
                        seq["is_called"] = curr_result[0]["is_called"]
                except:
                    seq["last_value"] = None
                    seq["is_called"] = None
            
            sequences_by_node[node_ip] = sequences
            manager.close()
            
        except Exception as e:
            logger.error(f"Failed to get sequences from {node_ip}: {e}")
            sequences_by_node[node_ip] = {"error": str(e)}
    
    # Analyze sequence configuration consistency
    sequence_analysis = []
    for seq_name in all_sequences:
        seq_data = {
            "name": seq_name,
            "nodes": {},
            "is_consistent": True,
            "recommendations": []
        }
        
        base_increment = None
        for node_ip, node_seqs in sequences_by_node.items():
            if isinstance(node_seqs, dict) and "error" in node_seqs:
                seq_data["nodes"][node_ip] = {"error": node_seqs["error"]}
                continue
                
            for seq in node_seqs:
                if f"{seq['schema_name']}.{seq['sequence_name']}" == seq_name:
                    seq_data["nodes"][node_ip] = {
                        "increment_by": seq["increment_by"],
                        "start_value": seq["start_value"],
                        "last_value": seq.get("last_value"),
                        "min_value": seq["min_value"],
                        "max_value": seq["max_value"]
                    }
                    
                    if base_increment is None:
                        base_increment = seq["increment_by"]
                    elif base_increment != seq["increment_by"]:
                        seq_data["is_consistent"] = False
                    break
        
        # Add recommendations for multi-master
        num_nodes = len([n for n in nodes if n.get("role") not in ["pgbouncer", "pooler"]])
        if base_increment == 1 and num_nodes > 1:
            seq_data["recommendations"].append(
                f"Consider setting INCREMENT BY {num_nodes} with different START values for each node to avoid conflicts"
            )
        
        sequence_analysis.append(seq_data)
    
    return {
        "total_sequences": len(all_sequences),
        "nodes": list(sequences_by_node.keys()),
        "sequences": sequence_analysis,
        "raw_data": sequences_by_node
    }


@router.post("/sequences/configure")
async def configure_sequence(
    cluster_id: str,
    database: str,
    schema_name: str,
    sequence_name: str,
    increment_by: int,
    db=Depends(get_db)
):
    """Configure a sequence for multi-master replication"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    nodes = conn_info["nodes"]
    password = conn_info["password"]
    
    results = []
    node_index = 0
    
    for node in nodes:
        node_ip = node.get("host") or node.get("ip")
        if node.get("role") in ["pgbouncer", "pooler"]:
            continue
            
        try:
            manager = PostgresConnection(
                host=node_ip,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=database
            )
            
            # Calculate start value for this node
            # Each node gets: node_index + 1 as start, with increment = num_nodes
            start_value = node_index + 1
            
            alter_query = f"""
                ALTER SEQUENCE {schema_name}.{sequence_name}
                INCREMENT BY {increment_by}
                RESTART WITH {start_value}
            """
            manager.execute_query(alter_query)
            manager.close()
            
            results.append({
                "node": node_ip,
                "status": "success",
                "increment_by": increment_by,
                "start_value": start_value
            })
            
            node_index += 1
            
        except Exception as e:
            results.append({
                "node": node_ip,
                "status": "error",
                "error": str(e)
            })
    
    return {
        "sequence": f"{schema_name}.{sequence_name}",
        "results": results
    }


@router.post("/sequences/create-safe")
async def create_safe_sequence(
    cluster_id: str,
    database: str,
    schema_name: str,
    sequence_name: str,
    db=Depends(get_db)
):
    """Create a new sequence configured for multi-master"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    nodes = [n for n in conn_info["nodes"] if n.get("role") not in ["pgbouncer", "pooler"]]
    password = conn_info["password"]
    num_nodes = len(nodes)
    
    results = []
    
    for idx, node in enumerate(nodes):
        node_ip = node.get("host") or node.get("ip")
        
        try:
            manager = PostgresConnection(
                host=node_ip,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=database
            )
            
            # Create sequence with proper increment and start
            start_value = idx + 1
            create_query = f"""
                CREATE SEQUENCE IF NOT EXISTS {schema_name}.{sequence_name}
                INCREMENT BY {num_nodes}
                START WITH {start_value}
                NO CYCLE
            """
            manager.execute_query(create_query)
            manager.close()
            
            results.append({
                "node": node_ip,
                "status": "success",
                "start_value": start_value,
                "increment_by": num_nodes
            })
            
        except Exception as e:
            results.append({
                "node": node_ip,
                "status": "error",
                "error": str(e)
            })
    
    return {
        "sequence": f"{schema_name}.{sequence_name}",
        "num_nodes": num_nodes,
        "results": results
    }


# ============================================================================
# SCHEMA COMPARISON
# ============================================================================

@router.get("/schema-compare")
async def compare_schemas(
    cluster_id: str,
    database: str = "postgres",
    schema_name: str = "public",
    db=Depends(get_db)
):
    """Compare schema structure across all nodes"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    nodes = conn_info["nodes"]
    password = conn_info["password"]
    
    schemas_by_node = {}
    
    for node in nodes:
        node_ip = node.get("host") or node.get("ip")
        if node.get("role") in ["pgbouncer", "pooler"]:
            continue
            
        try:
            manager = PostgresConnection(
                host=node_ip,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=database
            )
            
            # Get tables
            tables_query = f"""
                SELECT 
                    c.relname as table_name,
                    pg_catalog.pg_get_userbyid(c.relowner) as owner,
                    pg_catalog.pg_size_pretty(pg_catalog.pg_relation_size(c.oid)) as size
                FROM pg_class c
                JOIN pg_namespace n ON c.relnamespace = n.oid
                WHERE c.relkind = 'r'
                  AND n.nspname = '{schema_name}'
                ORDER BY c.relname
            """
            tables = manager.execute_query(tables_query)
            
            # Get columns for each table
            tables_with_columns = []
            for table in tables:
                columns_query = f"""
                    SELECT 
                        a.attname as column_name,
                        pg_catalog.format_type(a.atttypid, a.atttypmod) as data_type,
                        a.attnotnull as not_null,
                        pg_get_expr(d.adbin, d.adrelid) as default_value,
                        a.attnum as position
                    FROM pg_attribute a
                    LEFT JOIN pg_attrdef d ON (a.attrelid = d.adrelid AND a.attnum = d.adnum)
                    JOIN pg_class c ON a.attrelid = c.oid
                    JOIN pg_namespace n ON c.relnamespace = n.oid
                    WHERE c.relname = '{table["table_name"]}'
                      AND n.nspname = '{schema_name}'
                      AND a.attnum > 0
                      AND NOT a.attisdropped
                    ORDER BY a.attnum
                """
                columns = manager.execute_query(columns_query)
                
                # Get indexes
                indexes_query = f"""
                    SELECT 
                        i.relname as index_name,
                        pg_get_indexdef(i.oid) as index_def
                    FROM pg_index x
                    JOIN pg_class c ON c.oid = x.indrelid
                    JOIN pg_class i ON i.oid = x.indexrelid
                    JOIN pg_namespace n ON c.relnamespace = n.oid
                    WHERE c.relname = '{table["table_name"]}'
                      AND n.nspname = '{schema_name}'
                    ORDER BY i.relname
                """
                indexes = manager.execute_query(indexes_query)
                
                # Get constraints
                constraints_query = f"""
                    SELECT 
                        conname as constraint_name,
                        contype as constraint_type,
                        pg_get_constraintdef(c.oid) as constraint_def
                    FROM pg_constraint c
                    JOIN pg_class t ON c.conrelid = t.oid
                    JOIN pg_namespace n ON t.relnamespace = n.oid
                    WHERE t.relname = '{table["table_name"]}'
                      AND n.nspname = '{schema_name}'
                    ORDER BY conname
                """
                constraints = manager.execute_query(constraints_query)
                
                tables_with_columns.append({
                    **table,
                    "columns": columns,
                    "indexes": indexes,
                    "constraints": constraints,
                    "column_hash": hash(str([(c["column_name"], c["data_type"], c["not_null"]) for c in columns]))
                })
            
            # Get functions
            functions_query = f"""
                SELECT 
                    p.proname as function_name,
                    pg_get_function_arguments(p.oid) as arguments,
                    pg_get_function_result(p.oid) as return_type
                FROM pg_proc p
                JOIN pg_namespace n ON p.pronamespace = n.oid
                WHERE n.nspname = '{schema_name}'
                ORDER BY p.proname
            """
            functions = manager.execute_query(functions_query)
            
            # Get triggers
            triggers_query = f"""
                SELECT 
                    t.tgname as trigger_name,
                    c.relname as table_name,
                    pg_get_triggerdef(t.oid) as trigger_def
                FROM pg_trigger t
                JOIN pg_class c ON t.tgrelid = c.oid
                JOIN pg_namespace n ON c.relnamespace = n.oid
                WHERE n.nspname = '{schema_name}'
                  AND NOT t.tgisinternal
                ORDER BY c.relname, t.tgname
            """
            triggers = manager.execute_query(triggers_query)
            
            schemas_by_node[node_ip] = {
                "tables": tables_with_columns,
                "functions": functions,
                "triggers": triggers,
                "table_count": len(tables_with_columns),
                "function_count": len(functions),
                "trigger_count": len(triggers)
            }
            
            manager.close()
            
        except Exception as e:
            logger.error(f"Failed to get schema from {node_ip}: {e}")
            schemas_by_node[node_ip] = {"error": str(e)}
    
    # Compare schemas
    differences = []
    node_ips = [k for k, v in schemas_by_node.items() if not isinstance(v, dict) or "error" not in v]
    
    if len(node_ips) >= 2:
        base_node = node_ips[0]
        base_schema = schemas_by_node[base_node]
        base_tables = {t["table_name"]: t for t in base_schema.get("tables", [])}
        
        for other_node in node_ips[1:]:
            other_schema = schemas_by_node[other_node]
            other_tables = {t["table_name"]: t for t in other_schema.get("tables", [])}
            
            # Find missing tables
            for table_name in base_tables:
                if table_name not in other_tables:
                    differences.append({
                        "type": "missing_table",
                        "object": table_name,
                        "present_in": base_node,
                        "missing_in": other_node
                    })
                else:
                    # Compare columns
                    base_cols = base_tables[table_name]["column_hash"]
                    other_cols = other_tables[table_name]["column_hash"]
                    if base_cols != other_cols:
                        differences.append({
                            "type": "column_mismatch",
                            "object": table_name,
                            "nodes": [base_node, other_node],
                            "base_columns": [c["column_name"] for c in base_tables[table_name]["columns"]],
                            "other_columns": [c["column_name"] for c in other_tables[table_name]["columns"]]
                        })
                    
                    # Compare indexes
                    base_idx = set(i["index_name"] for i in base_tables[table_name].get("indexes", []))
                    other_idx = set(i["index_name"] for i in other_tables[table_name].get("indexes", []))
                    if base_idx != other_idx:
                        differences.append({
                            "type": "index_mismatch",
                            "object": table_name,
                            "nodes": [base_node, other_node],
                            "missing_in_other": list(base_idx - other_idx),
                            "extra_in_other": list(other_idx - base_idx)
                        })
            
            # Find extra tables in other node
            for table_name in other_tables:
                if table_name not in base_tables:
                    differences.append({
                        "type": "extra_table",
                        "object": table_name,
                        "present_in": other_node,
                        "missing_in": base_node
                    })
    
    # Summary
    summary = {
        "total_nodes": len(node_ips),
        "nodes_compared": node_ips,
        "total_differences": len(differences),
        "is_consistent": len(differences) == 0,
        "difference_types": {}
    }
    
    for diff in differences:
        diff_type = diff["type"]
        summary["difference_types"][diff_type] = summary["difference_types"].get(diff_type, 0) + 1
    
    return {
        "summary": summary,
        "differences": differences,
        "schemas_by_node": schemas_by_node
    }


@router.post("/schema-sync")
async def sync_schema_object(
    cluster_id: str,
    database: str,
    object_type: str,  # "table", "index", "function", "trigger"
    object_name: str,
    source_node: str,
    target_nodes: List[str],
    db=Depends(get_db)
):
    """Sync a schema object from source to target nodes"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    password = conn_info["password"]
    
    # Get DDL from source node
    try:
        source_manager = PostgresConnection(
            host=source_node,
            port=conn_info["port"],
            user=conn_info["user"],
            password=password,
            database=database
        )
        
        if object_type == "table":
            # Get table DDL - this is complex, simplified version
            ddl_query = f"""
                SELECT 
                    'CREATE TABLE IF NOT EXISTS ' || quote_ident(n.nspname) || '.' || quote_ident(c.relname) || ' (' ||
                    string_agg(
                        quote_ident(a.attname) || ' ' || pg_catalog.format_type(a.atttypid, a.atttypmod) ||
                        CASE WHEN a.attnotnull THEN ' NOT NULL' ELSE '' END,
                        ', ' ORDER BY a.attnum
                    ) || ')' as ddl
                FROM pg_class c
                JOIN pg_namespace n ON c.relnamespace = n.oid
                JOIN pg_attribute a ON a.attrelid = c.oid
                WHERE c.relname = '{object_name.split(".")[-1]}'
                  AND n.nspname = '{object_name.split(".")[0] if "." in object_name else "public"}'
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                GROUP BY n.nspname, c.relname
            """
        elif object_type == "index":
            ddl_query = f"SELECT pg_get_indexdef('{object_name}'::regclass) as ddl"
        elif object_type == "function":
            ddl_query = f"SELECT pg_get_functiondef('{object_name}'::regproc) as ddl"
        else:
            return {"error": f"Unsupported object type: {object_type}"}
        
        ddl_result = source_manager.execute_query(ddl_query)
        if not ddl_result:
            return {"error": f"Could not get DDL for {object_name}"}
        
        ddl = ddl_result[0]["ddl"]
        source_manager.close()
        
    except Exception as e:
        return {"error": f"Failed to get DDL from source: {str(e)}"}
    
    # Apply to target nodes
    results = []
    for target in target_nodes:
        try:
            target_manager = PostgresConnection(
                host=target,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=database
            )
            
            target_manager.execute_query(ddl)
            target_manager.close()
            
            results.append({
                "node": target,
                "status": "success"
            })
            
        except Exception as e:
            results.append({
                "node": target,
                "status": "error",
                "error": str(e)
            })
    
    return {
        "object": object_name,
        "object_type": object_type,
        "ddl_applied": ddl,
        "results": results
    }


# ============================================================================
# ENHANCED TABLE MANAGEMENT
# ============================================================================

@router.get("/tables/detailed")
async def get_tables_detailed(
    cluster_id: str,
    database: str = "postgres",
    schema_name: str = "public",
    db=Depends(get_db)
):
    """Get detailed table information including replication status across nodes"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    nodes = conn_info["nodes"]
    password = conn_info["password"]
    
    tables_info = {}
    
    for node in nodes:
        node_ip = node.get("host") or node.get("ip")
        if node.get("role") in ["pgbouncer", "pooler"]:
            continue
            
        try:
            manager = PostgresConnection(
                host=node_ip,
                port=conn_info["port"],
                user=conn_info["user"],
                password=password,
                database=database
            )
            
            # Get tables with replication info
            tables_query = f"""
                SELECT 
                    n.nspname as schema_name,
                    c.relname as table_name,
                    pg_size_pretty(pg_relation_size(c.oid)) as size,
                    pg_relation_size(c.oid) as size_bytes,
                    (SELECT count(*) FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped) as column_count,
                    c.reltuples::bigint as estimated_rows,
                    COALESCE(
                        (SELECT string_agg(rs.set_name, ', ')
                         FROM spock.replication_set rs
                         JOIN spock.replication_set_table rst ON rs.set_id = rst.set_id
                         WHERE rst.set_reloid = c.oid),
                        ''
                    ) as in_replication_sets,
                    EXISTS(
                        SELECT 1 FROM pg_index i 
                        WHERE i.indrelid = c.oid AND i.indisprimary
                    ) as has_primary_key
                FROM pg_class c
                JOIN pg_namespace n ON c.relnamespace = n.oid
                WHERE c.relkind = 'r'
                  AND n.nspname = '{schema_name}'
                ORDER BY c.relname
            """
            tables = manager.execute_query(tables_query)
            
            for table in tables:
                table_key = f"{table['schema_name']}.{table['table_name']}"
                if table_key not in tables_info:
                    tables_info[table_key] = {
                        "schema_name": table["schema_name"],
                        "table_name": table["table_name"],
                        "has_primary_key": table["has_primary_key"],
                        "column_count": table["column_count"],
                        "nodes": {}
                    }
                
                tables_info[table_key]["nodes"][node_ip] = {
                    "size": table["size"],
                    "size_bytes": table["size_bytes"],
                    "estimated_rows": table["estimated_rows"],
                    "in_replication_sets": table["in_replication_sets"],
                    "is_replicated": bool(table["in_replication_sets"])
                }
            
            manager.close()
            
        except Exception as e:
            logger.error(f"Failed to get tables from {node_ip}: {e}")
    
    # Calculate replication status
    tables_list = []
    for table_key, table_data in tables_info.items():
        replicated_nodes = sum(1 for n in table_data["nodes"].values() if n.get("is_replicated"))
        total_nodes = len(table_data["nodes"])
        
        table_data["replication_status"] = {
            "replicated_on_nodes": replicated_nodes,
            "total_nodes": total_nodes,
            "fully_replicated": replicated_nodes == total_nodes,
            "not_replicated": replicated_nodes == 0
        }
        
        # Warning if no primary key (needed for replication)
        if not table_data["has_primary_key"]:
            table_data["warnings"] = ["Table has no primary key - required for replication"]
        else:
            table_data["warnings"] = []
        
        tables_list.append(table_data)
    
    return {
        "total_tables": len(tables_list),
        "schema": schema_name,
        "database": database,
        "tables": tables_list
    }


@router.post("/tables/add-all")
async def add_all_tables_to_replication(
    cluster_id: str,
    database: str,
    schema_name: str,
    replication_set: str = "default",
    only_with_pk: bool = True,
    db=Depends(get_db)
):
    """Add all tables in a schema to replication"""
    conn_info = get_cluster_connection_info(cluster_id, db)
    
    try:
        manager = PostgresConnection(
            host=conn_info["host"],
            port=conn_info["port"],
            user=conn_info["user"],
            password=conn_info["password"],
            database=database
        )
        
        # Get tables to add
        pk_filter = """
            AND EXISTS(
                SELECT 1 FROM pg_index i 
                WHERE i.indrelid = c.oid AND i.indisprimary
            )
        """ if only_with_pk else ""
        
        tables_query = f"""
            SELECT n.nspname as schema_name, c.relname as table_name
            FROM pg_class c
            JOIN pg_namespace n ON c.relnamespace = n.oid
            WHERE c.relkind = 'r'
              AND n.nspname = '{schema_name}'
              AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'spock')
              {pk_filter}
              AND NOT EXISTS(
                  SELECT 1 FROM spock.replication_set_table rst
                  WHERE rst.set_reloid = c.oid
              )
            ORDER BY c.relname
        """
        tables = manager.execute_query(tables_query)
        
        results = []
        for table in tables:
            try:
                add_query = f"""
                    SELECT spock.repset_add_table(
                        set_name := '{replication_set}',
                        relation := '{table["schema_name"]}.{table["table_name"]}',
                        synchronize_data := true
                    )
                """
                manager.execute_query(add_query)
                results.append({
                    "table": f"{table['schema_name']}.{table['table_name']}",
                    "status": "success"
                })
            except Exception as e:
                results.append({
                    "table": f"{table['schema_name']}.{table['table_name']}",
                    "status": "error",
                    "error": str(e)
                })
        
        manager.close()
        
        return {
            "replication_set": replication_set,
            "tables_processed": len(results),
            "success_count": sum(1 for r in results if r["status"] == "success"),
            "error_count": sum(1 for r in results if r["status"] == "error"),
            "results": results
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to add tables: {str(e)}")
