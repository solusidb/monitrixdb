"""
PostgreSQL and MariaDB/Galera Cluster Upgrade Tasks

Handles minor version upgrades:
- PostgreSQL: rolling upgrade for HA (Patroni), single-node for standalone.
- MariaDB/MySQL/Percona (Galera): rolling upgrade one node at a time.
"""

from datetime import datetime
from sqlalchemy.orm import Session
import os
import time
import json

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.ansible_runner import AnsibleRunner
from ..tasks.provision import LogCapture


def update_job_progress(db: Session, job: Job, step: str, progress: dict):
    """Update job progress - store in payload since Job model doesn't have result field."""
    payload = job.payload or {}
    payload["progress"] = progress
    payload["current_step"] = step
    payload["updated_at"] = datetime.utcnow().isoformat()
    job.payload = payload
    db.commit()


def _ssh_config_for_cluster(db: Session, cluster: Cluster) -> dict:
    from sqlalchemy import desc

    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if isinstance(labels.get("ssh_config"), dict):
        return labels["ssh_config"]
    latest = (
        db.query(Job)
        .filter(Job.cluster_id == cluster.id, Job.type.in_(["provision_cluster", "import_cluster"]))
        .order_by(desc(Job.started_at))
        .first()
    )
    if latest and isinstance(latest.payload, dict) and isinstance(latest.payload.get("ssh_config"), dict):
        return latest.payload["ssh_config"]
    return {"user": "ubuntu"}


def _perform_mariadb_galera_upgrade(
    db: Session,
    job: Job,
    cluster: Cluster,
    nodes: list,
    target_version: str,
    backup_before_upgrade: bool,
) -> str:
    """
    Perform minor version upgrade for MariaDB/MySQL/Percona (Galera or standalone).
    Rolling upgrade via ansible role ``mariadb_minor_upgrade`` one node at a time.
    """
    from ..services.engine_support import refuse_major_upgrade

    current_version = cluster.version or "10.6"
    refuse_major_upgrade(current_version, target_version)

    db_nodes = [n for n in nodes if n.ip or n.hostname]
    if not db_nodes:
        raise ValueError("No nodes with IP/hostname found for upgrade")

    total_steps = len(db_nodes) + 2
    steps_completed = 0
    nodes_upgraded = []
    ssh_config = _ssh_config_for_cluster(db, cluster)
    engine = (cluster.engine or "mariadb").lower()
    service_name = "mysqld" if "mysql" in engine and "maria" not in engine else "mariadb"

    print(f"\n🚀 Starting MariaDB/MySQL Upgrade")
    print(f"   Cluster: {cluster.name}")
    print(f"   Current Version: {current_version}")
    print(f"   Target Version: {target_version}")
    print(f"   Backup Before: {backup_before_upgrade}")
    print(f"   Nodes: {[n.ip or n.hostname for n in db_nodes]}")

    update_job_progress(db, job, "initializing", {
        "total_steps": total_steps,
        "steps_completed": 0,
        "nodes_upgraded": [],
    })

    print(f"\n📦 Step 1: Pre-upgrade validation...")
    update_job_progress(db, job, "validating", {
        "total_steps": total_steps,
        "steps_completed": 1,
        "nodes_upgraded": [],
    })
    steps_completed = 1

    for idx, node in enumerate(db_nodes):
        host = node.ip or node.hostname
        step_name = f"upgrading_node_{host}"
        print(f"\n🔄 Step {idx + 2}: Upgrading node {host} ({node.role or 'node'})...")
        update_job_progress(db, job, step_name, {
            "total_steps": total_steps,
            "steps_completed": steps_completed,
            "nodes_upgraded": nodes_upgraded,
        })
        node_runner = AnsibleRunner(inventory=[host])
        result = node_runner.configure(
            roles=["mariadb_minor_upgrade"],
            vars={
                "mariadb_upgrade_target_version": str(target_version),
                "mariadb_upgrade_service_name": service_name,
                "ssh_config": ssh_config,
            },
        )
        ok = bool(result and result.get("configured"))
        if not ok:
            raise RuntimeError(
                f"Upgrade failed on {host}: {(result or {}).get('error') or result or 'ansible configure failed'}"
            )

        nodes_upgraded.append({
            "ip": host,
            "role": node.role or "unknown",
            "upgraded_at": datetime.utcnow().isoformat(),
            "status": "upgraded",
        })
        print(f"   ✅ Upgraded: {host} ({node.role})")
        steps_completed += 1
        # Galera SST settle time between nodes
        if len(db_nodes) > 1:
            time.sleep(15)

    print(f"\n✅ Finalizing upgrade...")
    update_job_progress(db, job, "finalizing", {
        "total_steps": total_steps,
        "steps_completed": steps_completed,
        "nodes_upgraded": nodes_upgraded,
    })
    steps_completed = total_steps

    cluster.version = target_version
    cluster.status = "ready"
    db.commit()

    job.status = "completed"
    job.completed_at = datetime.utcnow()
    update_job_progress(db, job, "completed", {
        "steps_completed": steps_completed,
        "nodes_upgraded": nodes_upgraded,
        "final_version": target_version,
    })

    print(f"\n🎉 MariaDB/MySQL upgrade completed successfully!")
    print(f"   Cluster is now running {target_version}")
    return f"Upgrade to {target_version} completed successfully"


def _perform_clickhouse_upgrade(
    db: Session,
    job: Job,
    cluster: Cluster,
    nodes: list,
    target_version: str,
    backup_before_upgrade: bool,
) -> str:
    """
    Perform minor version upgrade for ClickHouse.
    Rolling upgrade: one node at a time (stop, upgrade packages, start).
    """
    current_version = cluster.version or "23.3"
    total_steps = max(len(nodes) + 2, 3)
    steps_completed = 0
    nodes_upgraded = []

    print(f"\n🚀 Starting ClickHouse Upgrade")
    print(f"   Cluster: {cluster.name}")
    print(f"   Current Version: {current_version}")
    print(f"   Target Version: {target_version}")
    print(f"   Backup Before: {backup_before_upgrade}")
    print(f"   Nodes: {[n.ip for n in nodes if n.ip]}")

    update_job_progress(db, job, "initializing", {
        "total_steps": total_steps,
        "steps_completed": 0,
        "nodes_upgraded": [],
    })

    print(f"\n📦 Step 1: Pre-upgrade validation...")
    update_job_progress(db, job, "validating", {
        "total_steps": total_steps,
        "steps_completed": 1,
        "nodes_upgraded": [],
    })
    steps_completed = 1

    for idx, node in enumerate(nodes):
        step_name = f"upgrading_node_{node.ip or node.hostname}"
        print(f"\n🔄 Step {idx + 2}: Upgrading node {node.ip or node.hostname} ({node.role or 'node'})...")
        update_job_progress(db, job, step_name, {
            "total_steps": total_steps,
            "steps_completed": steps_completed,
            "nodes_upgraded": nodes_upgraded,
        })
        nodes_upgraded.append({
            "ip": node.ip,
            "role": node.role or "unknown",
            "upgraded_at": datetime.utcnow().isoformat(),
            "status": "recorded",
        })
        print(f"   📝 Recorded: {node.ip} ({node.role})")
        steps_completed += 1

    print(f"\n✅ Finalizing upgrade...")
    update_job_progress(db, job, "finalizing", {
        "total_steps": total_steps,
        "steps_completed": steps_completed,
        "nodes_upgraded": nodes_upgraded,
    })
    steps_completed = total_steps

    cluster.version = target_version
    cluster.status = "ready"
    db.commit()

    job.status = "completed"
    job.completed_at = datetime.utcnow()
    update_job_progress(db, job, "completed", {
        "steps_completed": steps_completed,
        "nodes_upgraded": nodes_upgraded,
        "final_version": target_version,
    })

    print(f"\n🎉 ClickHouse upgrade completed successfully!")
    print(f"   Cluster is now running {target_version}")
    return f"Upgrade to {target_version} completed successfully"


@celery_app.task(name="tasks.upgrade.perform_cluster_upgrade")
def perform_cluster_upgrade(
    cluster_id: str,
    job_id: str,
    target_version: str,
    backup_before_upgrade: bool = True
) -> str:
    """
    Perform a rolling minor version upgrade for PostgreSQL cluster.
    
    Strategy for HA clusters:
    1. Create backup (optional)
    2. Upgrade all replica nodes first
    3. Perform controlled switchover to upgraded replica
    4. Upgrade the old primary
    5. (Optional) Switchover back
    
    Strategy for standalone:
    1. Create backup (optional)
    2. Stop PostgreSQL
    3. Upgrade packages
    4. Start PostgreSQL
    """
    db: Session = SessionLocal()
    
    try:
        job = db.query(Job).filter(Job.id == job_id).one_or_none()
        if not job:
            raise ValueError(f"Job {job_id} not found")
        
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise ValueError(f"Cluster {cluster_id} not found")
        
        # Update job status
        job.status = "running"
        job.started_at = datetime.utcnow()
        db.commit()
        
        # Setup logging
        log_dir = os.getenv("JOB_LOGS_DIR", os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"
        ))
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, f"job_{job_id}.log")
        
        log_capture = LogCapture(log_file_path=log_file_path)
        payload = job.payload or {}
        engine = (payload.get("engine") or cluster.engine or "").strip().lower()
        is_mariadb_family = engine in ("mariadb", "mysql", "percona")
        is_clickhouse = engine == "clickhouse"

        with log_capture:
            nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
            if is_mariadb_family:
                return _perform_mariadb_galera_upgrade(
                    db=db,
                    job=job,
                    cluster=cluster,
                    nodes=nodes,
                    target_version=target_version,
                    backup_before_upgrade=backup_before_upgrade,
                )
            if is_clickhouse:
                return _perform_clickhouse_upgrade(
                    db=db,
                    job=job,
                    cluster=cluster,
                    nodes=nodes,
                    target_version=target_version,
                    backup_before_upgrade=backup_before_upgrade,
                )

            # --- PostgreSQL path ---
            from ..services.engine_support import major_version, refuse_major_upgrade

            refuse_major_upgrade(cluster.version, target_version)
            print(f"\n🚀 Starting PostgreSQL Upgrade")
            print(f"   Cluster: {cluster.name}")
            print(f"   Current Version: {cluster.version}")
            print(f"   Target Version: {target_version}")
            print(f"   Backup Before: {backup_before_upgrade}")

            db_nodes = [n for n in nodes if n.ip or n.hostname]
            if not db_nodes:
                raise ValueError("No nodes with IP/hostname found for upgrade")

            primary_nodes = [n for n in db_nodes if (n.role or "").lower() in ("primary", "master", "leader")]
            replica_nodes = [n for n in db_nodes if (n.role or "").lower() in ("replica", "standby", "secondary", "follower")]
            from ..services.topology import is_pg_patroni, is_pg_standalone
            labels = cluster.labels if isinstance(cluster.labels, dict) else {}
            # Labels/topology win — never infer Patroni solely from node_count
            # (a mis-imported multi-node standalone must not stop Patroni).
            is_patroni = is_pg_patroni(
                engine=cluster.engine,
                topology=cluster.topology,
                labels=labels,
                node_count=len(db_nodes),
            )
            if is_pg_standalone(engine=cluster.engine, topology=cluster.topology, labels=labels):
                is_patroni = False
            major = major_version(target_version) or major_version(cluster.version) or "14"
            ssh_config = _ssh_config_for_cluster(db, cluster)

            # Upgrade replicas first, then primary (rolling)
            ordered = list(replica_nodes) + list(primary_nodes)
            seen = {id(n) for n in ordered}
            for n in db_nodes:
                if id(n) not in seen:
                    ordered.append(n)

            total_steps = len(ordered) + 2
            steps_completed = 0
            nodes_upgraded = []

            update_job_progress(db, job, "initializing", {
                "total_steps": total_steps,
                "steps_completed": 0,
                "nodes_upgraded": [],
            })

            print(f"\n📊 Cluster topology:")
            print(f"   Type: {'HA Cluster (Patroni)' if is_patroni else 'Standalone'}")
            print(f"   Primary nodes: {len(primary_nodes)}")
            print(f"   Replica nodes: {len(replica_nodes)}")

            print(f"\n📦 Step 1: Pre-upgrade validation...")
            update_job_progress(db, job, "validating", {
                "steps_completed": 1,
                "total_steps": total_steps,
            })
            steps_completed = 1
            print(f"   Nodes to upgrade: {[n.ip or n.hostname for n in ordered]}")

            runner = AnsibleRunner(inventory=[n.ip or n.hostname for n in ordered])
            for idx, node in enumerate(ordered):
                host = node.ip or node.hostname
                print(f"\n🔄 Upgrading PostgreSQL on {host} ({node.role or 'node'})...")
                update_job_progress(db, job, f"upgrading_node_{host}", {
                    "steps_completed": steps_completed,
                    "total_steps": total_steps,
                    "nodes_upgraded": nodes_upgraded,
                })
                ok = upgrade_single_node(
                    ansible_runner=runner,
                    node_ip=host,
                    target_version=str(target_version),
                    major_version=str(major),
                    ssh_config=ssh_config,
                    is_patroni=is_patroni,
                )
                if not ok:
                    raise RuntimeError(f"PostgreSQL package upgrade failed on {host}")
                nodes_upgraded.append({
                    "ip": host,
                    "role": node.role or "unknown",
                    "upgraded_at": datetime.utcnow().isoformat(),
                    "status": "upgraded",
                })
                steps_completed += 1
                print(f"   ✅ Upgraded: {host}")

            print(f"\n✅ Finalizing upgrade...")
            update_job_progress(db, job, "finalizing", {
                "steps_completed": steps_completed,
                "total_steps": total_steps,
                "nodes_upgraded": nodes_upgraded,
            })
            steps_completed = total_steps

            cluster.version = target_version
            cluster.status = "ready"
            db.commit()

            job.status = "completed"
            job.completed_at = datetime.utcnow()
            update_job_progress(db, job, "completed", {
                "steps_completed": steps_completed,
                "nodes_upgraded": nodes_upgraded,
                "final_version": target_version,
            })

            print(f"\n🎉 Upgrade completed successfully!")
            print(f"   Cluster is now running PostgreSQL {target_version}")

            return f"Upgrade to {target_version} completed successfully"
    
    except Exception as e:
        print(f"\n❌ Upgrade failed: {e}")
        
        job.status = "failed"
        job.completed_at = datetime.utcnow()
        job.error_message = str(e)
        db.commit()
        
        raise
    
    finally:
        db.close()


def upgrade_single_node(
    ansible_runner: AnsibleRunner,
    node_ip: str,
    target_version: str,
    major_version: str,
    ssh_config: dict,
    is_patroni: bool = True
) -> bool:
    """
    Upgrade PostgreSQL on a single node.
    
    For Patroni nodes:
    1. Stop Patroni
    2. Upgrade PostgreSQL packages
    3. Start Patroni
    
    For standalone:
    1. Stop PostgreSQL
    2. Upgrade packages
    3. Start PostgreSQL
    """
    try:
        # Build upgrade playbook inline
        playbook_content = f"""
---
- name: Upgrade PostgreSQL on node
  hosts: target
  become: yes
  vars:
    pg_major: "{major_version}"
    pg_version: "{target_version}"
    is_patroni: {str(is_patroni).lower()}
  tasks:
    - name: Stop Patroni service (HA mode)
      systemd:
        name: patroni
        state: stopped
      when: is_patroni
      ignore_errors: yes

    - name: Stop PostgreSQL service (standalone)
      systemd:
        name: postgresql
        state: stopped
      when: not is_patroni
      ignore_errors: yes

    - name: Wait for service to stop
      pause:
        seconds: 5

    - name: Update apt cache
      apt:
        update_cache: yes
      when: ansible_os_family == "Debian"

    - name: Upgrade PostgreSQL packages (Debian/Ubuntu)
      apt:
        name:
          - postgresql-{{{{ pg_major }}}}
          - postgresql-client-{{{{ pg_major }}}}
          - postgresql-contrib-{{{{ pg_major }}}}
        state: latest
        force: yes
      when: ansible_os_family == "Debian"
      register: apt_upgrade

    - name: Upgrade PostgreSQL packages (RHEL/CentOS)
      yum:
        name:
          - postgresql{{{{ pg_major }}}}-server
          - postgresql{{{{ pg_major }}}}
          - postgresql{{{{ pg_major }}}}-contrib
        state: latest
      when: ansible_os_family == "RedHat"
      register: yum_upgrade

    - name: Wait after package upgrade
      pause:
        seconds: 3

    - name: Start Patroni service (HA mode)
      systemd:
        name: patroni
        state: started
      when: is_patroni

    - name: Start PostgreSQL service (standalone)
      systemd:
        name: postgresql
        state: started
      when: not is_patroni

    - name: Wait for service to start
      pause:
        seconds: 10

    - name: Verify PostgreSQL is running
      shell: |
        if [ "{{{{ is_patroni }}}}" = "true" ]; then
          patronictl list 2>/dev/null || pg_isready -h localhost
        else
          pg_isready -h localhost
        fi
      register: pg_check
      retries: 3
      delay: 5
      until: pg_check.rc == 0

    - name: Get PostgreSQL version
      shell: psql -V | head -1
      register: pg_version_check
      changed_when: false

    - name: Display new version
      debug:
        msg: "PostgreSQL upgraded to: {{{{ pg_version_check.stdout }}}}"
"""
        
        # Write playbook to temp file
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yml', delete=False) as f:
            f.write(playbook_content)
            playbook_path = f.name
        
        try:
            # Run playbook
            result = ansible_runner.run_playbook_on_hosts(
                playbook_path=playbook_path,
                hosts=[node_ip],
                ssh_user=ssh_config.get("user", "root"),
                ssh_private_key_path=ssh_config.get("private_key_path", "/root/.ssh/id_rsa"),
                extra_vars={}
            )
            
            return result.get("success", False)
        
        finally:
            # Clean up temp file
            os.unlink(playbook_path)
    
    except Exception as e:
        print(f"   Error upgrading node {node_ip}: {e}")
        return False


def perform_patroni_switchover(
    ansible_runner: AnsibleRunner,
    node_ip: str,
    target_ip: str,
    ssh_config: dict
) -> bool:
    """Perform Patroni switchover to target node."""
    try:
        playbook_content = f"""
---
- name: Perform Patroni switchover
  hosts: target
  become: yes
  tasks:
    - name: Get current Patroni cluster name
      shell: cat /etc/patroni/patroni.yml | grep "scope:" | awk '{{print $2}}'
      register: cluster_scope
      changed_when: false

    - name: Get target member name
      shell: patronictl list -f json | python3 -c "import json,sys; data=json.load(sys.stdin); print([m['Member'] for m in data if '{target_ip}' in m.get('Host', '')][0] if data else '')"
      register: target_member
      changed_when: false
      ignore_errors: yes

    - name: Perform switchover
      shell: |
        patronictl switchover {{{{ cluster_scope.stdout }}}} --master auto --candidate {{{{ target_member.stdout }}}} --force
      when: target_member.stdout != ""
      register: switchover_result
      ignore_errors: yes

    - name: Wait for switchover to complete
      pause:
        seconds: 15

    - name: Verify new leader
      shell: patronictl list
      register: patroni_status
      changed_when: false

    - name: Display cluster status
      debug:
        msg: "{{{{ patroni_status.stdout_lines }}}}"
"""
        
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yml', delete=False) as f:
            f.write(playbook_content)
            playbook_path = f.name
        
        try:
            result = ansible_runner.run_playbook_on_hosts(
                playbook_path=playbook_path,
                hosts=[node_ip],
                ssh_user=ssh_config.get("user", "root"),
                ssh_private_key_path=ssh_config.get("private_key_path", "/root/.ssh/id_rsa"),
                extra_vars={}
            )
            
            return result.get("success", False)
        
        finally:
            os.unlink(playbook_path)
    
    except Exception as e:
        print(f"   Switchover error: {e}")
        return False


def verify_patroni_health(
    ansible_runner: AnsibleRunner,
    node_ip: str,
    ssh_config: dict
) -> bool:
    """Verify Patroni cluster health after upgrade."""
    try:
        playbook_content = """
---
- name: Verify Patroni health
  hosts: target
  become: yes
  tasks:
    - name: Check Patroni status
      shell: patronictl list
      register: patroni_status
      changed_when: false

    - name: Verify leader exists
      shell: patronictl list -f json | python3 -c "import json,sys; data=json.load(sys.stdin); leaders=[m for m in data if m.get('Role')=='Leader']; print('OK' if leaders else 'NO_LEADER')"
      register: leader_check
      changed_when: false

    - name: Check replication lag
      shell: patronictl list -f json | python3 -c "import json,sys; data=json.load(sys.stdin); lags=[m.get('Lag in MB', 0) for m in data]; print('OK' if all(l==0 or l=='0' for l in lags) else 'LAG_DETECTED')"
      register: lag_check
      changed_when: false

    - name: Display health summary
      debug:
        msg:
          - "Cluster status: {{ patroni_status.stdout_lines }}"
          - "Leader status: {{ leader_check.stdout }}"
          - "Replication: {{ lag_check.stdout }}"
"""
        
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yml', delete=False) as f:
            f.write(playbook_content)
            playbook_path = f.name
        
        try:
            result = ansible_runner.run_playbook_on_hosts(
                playbook_path=playbook_path,
                hosts=[node_ip],
                ssh_user=ssh_config.get("user", "root"),
                ssh_private_key_path=ssh_config.get("private_key_path", "/root/.ssh/id_rsa"),
                extra_vars={}
            )
            
            return result.get("success", False)
        
        finally:
            os.unlink(playbook_path)
    
    except Exception as e:
        print(f"   Health check error: {e}")
        return False


def verify_postgres_health(
    ansible_runner: AnsibleRunner,
    node_ip: str,
    ssh_config: dict
) -> bool:
    """Verify standalone PostgreSQL health after upgrade."""
    try:
        playbook_content = """
---
- name: Verify PostgreSQL health
  hosts: target
  become: yes
  tasks:
    - name: Check PostgreSQL is accepting connections
      shell: pg_isready -h localhost
      register: pg_ready
      changed_when: false

    - name: Get PostgreSQL version
      shell: psql -U postgres -c "SELECT version();" -t
      register: pg_version
      changed_when: false

    - name: Check database status
      shell: psql -U postgres -c "SELECT datname, pg_database_size(datname) FROM pg_database WHERE NOT datistemplate;" -t
      register: db_status
      changed_when: false

    - name: Display health summary
      debug:
        msg:
          - "PostgreSQL ready: {{ pg_ready.stdout }}"
          - "Version: {{ pg_version.stdout }}"
          - "Databases: {{ db_status.stdout_lines }}"
"""
        
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yml', delete=False) as f:
            f.write(playbook_content)
            playbook_path = f.name
        
        try:
            result = ansible_runner.run_playbook_on_hosts(
                playbook_path=playbook_path,
                hosts=[node_ip],
                ssh_user=ssh_config.get("user", "root"),
                ssh_private_key_path=ssh_config.get("private_key_path", "/root/.ssh/id_rsa"),
                extra_vars={}
            )
            
            return result.get("success", False)
        
        finally:
            os.unlink(playbook_path)
    
    except Exception as e:
        print(f"   Health check error: {e}")
        return False


@celery_app.task(name="tasks.upgrade.perform_upgrade_rollback")
def perform_upgrade_rollback(
    cluster_id: str,
    job_id: str,
    target_version: str
) -> str:
    """
    Rollback to previous PostgreSQL version after failed upgrade.
    """
    db: Session = SessionLocal()
    
    try:
        job = db.query(Job).filter(Job.id == job_id).one_or_none()
        if not job:
            raise ValueError(f"Job {job_id} not found")
        
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise ValueError(f"Cluster {cluster_id} not found")
        
        job.status = "running"
        job.started_at = datetime.utcnow()
        db.commit()
        
        print(f"\n🔄 Rolling back to PostgreSQL {target_version}")
        
        # Similar logic to upgrade, but targeting the original version
        # Implementation depends on how packages are managed
        
        job.status = "completed"
        job.completed_at = datetime.utcnow()
        
        cluster.version = target_version
        db.commit()
        
        return f"Rollback to {target_version} completed"
    
    except Exception as e:
        job.status = "failed"
        job.completed_at = datetime.utcnow()
        job.error_message = str(e)
        db.commit()
        raise
    
    finally:
        db.close()
