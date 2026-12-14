"""Celery tasks for continuous Postgres Query Analytics sampling."""
import logging

from ..celery_app import celery_app
from ..database import SessionLocal
from ..services import qan_sampler as qan

logger = logging.getLogger(__name__)


@celery_app.task(name="tasks.qan_sampler.sample_all_clusters")
def sample_all_clusters() -> dict:
    db = SessionLocal()
    try:
        result = qan.sample_all_ready_clusters(db)
        logger.info(
            "QAN sampler finished: %s postgres/mysql cluster(s)",
            result.get("clusters_considered", 0),
        )
        return result
    except Exception as exc:
        logger.exception("QAN sample_all_clusters failed: %s", exc)
        return {"error": str(exc)}
    finally:
        db.close()


@celery_app.task(name="tasks.qan_sampler.sample_cluster")
def sample_cluster(cluster_id: str) -> dict:
    db = SessionLocal()
    try:
        from ..models import Cluster

        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            return {"error": "cluster_not_found", "cluster_id": cluster_id}
        return qan.sample_cluster(db, cluster)
    except Exception as exc:
        logger.exception("QAN sample_cluster %s failed: %s", cluster_id, exc)
        return {"error": str(exc), "cluster_id": cluster_id}
    finally:
        db.close()


@celery_app.task(name="tasks.qan_sampler.cleanup_old_samples")
def cleanup_old_samples(days: int = None) -> dict:
    db = SessionLocal()
    try:
        retention = days if days is not None else qan.QAN_RETENTION_DAYS
        deleted = qan.cleanup_old_samples(db, retention_days=retention)
        logger.info("QAN cleanup deleted %s sample row(s) (retention=%sd)", deleted, retention)
        return {"deleted": deleted, "retention_days": retention}
    except Exception as exc:
        logger.exception("QAN cleanup failed: %s", exc)
        return {"error": str(exc)}
    finally:
        db.close()
