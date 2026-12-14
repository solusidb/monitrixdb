import os
import shutil
import subprocess
import time
import json
import stat
from typing import Dict, Optional

class TerraformRunner:
    def __init__(self, workdir: str, cluster_config: Optional[Dict] = None):
        self.workdir = workdir
        os.makedirs(self.workdir, exist_ok=True)
        self.tf_path = shutil.which("terraform")
        self.cluster_config = cluster_config or {}
        # Create Terraform config - use mock for now, real GCP module later
        self._create_config()

    def _create_config(self):
        """Create Terraform config - mock for development or real GCP module"""
        use_mock = os.getenv("USE_MOCK_TERRAFORM", "true").lower() == "true"
        
        if use_mock:
            self._create_mock_config()
        else:
            self._create_gcp_config()
    
    def _create_mock_config(self):
        """Create a mock Terraform config for development/testing"""
        tf_config = """# Mock Terraform config for development
variable "cluster_id" {
  description = "Cluster ID"
  type        = string
  default     = "test-cluster"
}

# Mock output
output "instance_ips" {
  value = ["10.0.0.10", "10.0.0.11", "10.0.0.12"]
}

output "lb_endpoint" {
  value = "db-lb.example.internal:5432"
}
"""
        config_path = os.path.join(self.workdir, "main.tf")
        with open(config_path, "w") as f:
            f.write(tf_config)
    
    def _create_gcp_config(self):
        """Create Terraform config using real GCP PostgreSQL module"""
        profile = self.cluster_config.get("profile", {})
        if not profile or profile.get("provider_type") != "gcp":
            self._create_mock_config()
            return
        
        gcp_config = profile.get("config", {})
        gcp_creds = profile.get("credentials", {})
        
        if not gcp_config.get("projectId"):
            raise ValueError("GCP project ID not found in profile config")
        
        # Write GCP service account JSON to a secure file
        sa_json_file = os.path.join(self.workdir, "gcp_sa.json")
        if gcp_creds.get("service_account_json"):
            with open(sa_json_file, "w") as f:
                json.dump(json.loads(gcp_creds["service_account_json"]), f)
            # Secure the credentials file
            os.chmod(sa_json_file, stat.S_IRUSR | stat.S_IWUSR)
        
        # Copy the pg_cluster module to workdir
        module_src = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), "infra-terraform", "modules", "pg_cluster")
        
        # Create main.tf that uses the module
        cluster_name = self.cluster_config.get("name", "cluster")
        region = self.cluster_config.get("region", "us-central1")
        node_count = self.cluster_config.get("labels", {}).get("node_count", "3")
        machine_type = self.cluster_config.get("labels", {}).get("machine_type", "n2-standard-4")
        storage_gb = self.cluster_config.get("labels", {}).get("storage_gb", "200")
        
        main_tf = f"""terraform {{
  required_version = ">= 1.5.0"
  required_providers {{
    google = {{
      source  = "hashicorp/google"
      version = "~> 5.0"
    }}
  }}
  
  backend "local" {{
    path = "{self.workdir}/terraform.tfstate"
  }}
}}

# Configure GCP provider
provider "google" {{
  project = "{gcp_config.get('projectId')}"
  region  = "{region}"
  
  credentials = file("{sa_json_file}")
}}

# Use the pg_cluster module
module "pg_cluster" {{
  source = "./pg_cluster_module"
  
  project_id   = "{gcp_config.get('projectId')}"
  cluster_name = "{cluster_name}"
  region       = "{region}"
  node_count   = {node_count}
  machine_type = "{machine_type}"
  storage_gb   = {storage_gb}
  labels       = {json.dumps(self.cluster_config.get("labels", {}))}
}}

# Outputs
output "instance_ips" {{
  value = module.pg_cluster.instance_ips
}}

output "lb_endpoint" {{
  value = module.pg_cluster.lb_endpoint
}}

output "network" {{
  value = module.pg_cluster.network
}}
"""
        
        with open(os.path.join(self.workdir, "main.tf"), "w") as f:
            f.write(main_tf)
        
        # Copy the module directory
        if os.path.isdir(module_src):
            import shutil
            module_dst = os.path.join(self.workdir, "pg_cluster_module")
            shutil.copytree(module_src, module_dst, dirs_exist_ok=True)
        else:
            raise FileNotFoundError(f"PostgreSQL module not found at {module_src}")

    def plan(self, variables: Dict) -> Dict:
        use_mock = os.getenv("USE_MOCK_TERRAFORM", "true").lower() == "true"
        
        if use_mock or not self.tf_path:
            time.sleep(0.5)
            return {"planned": True}
        
        # Real Terraform execution
        try:
            subprocess.run(
                [self.tf_path, "init", "-input=false"],
                cwd=self.workdir,
                check=True,
                capture_output=True,
                text=True
            )
            result = subprocess.run(
                [self.tf_path, "plan", "-input=false", "-out=tfplan"],
                cwd=self.workdir,
                check=True,
                capture_output=True,
                text=True
            )
            return {"planned": True, "stdout": result.stdout}
        except subprocess.CalledProcessError as e:
            return {"planned": False, "error": e.stderr}

    def apply(self, variables: Dict) -> Dict:
        use_mock = os.getenv("USE_MOCK_TERRAFORM", "true").lower() == "true"
        
        if use_mock or not self.tf_path:
            # Fallback to mock output
            time.sleep(1.0)
            return {
                "instance_ips": ["10.0.0.10", "10.0.0.11", "10.0.0.12"],
                "lb_endpoint": "db-lb.example.internal:5432"
            }
        
        # Real Terraform execution
        try:
            # Run terraform apply
            result = subprocess.run(
                [self.tf_path, "apply", "-auto-approve", "-input=false"],
                cwd=self.workdir,
                check=True,
                capture_output=True,
                text=True
            )
            
            # Get outputs
            output_result = subprocess.run(
                [self.tf_path, "output", "-json"],
                cwd=self.workdir,
                check=True,
                capture_output=True,
                text=True
            )
            
            outputs = json.loads(output_result.stdout)
            
            # Parse the outputs
            instance_ips = outputs.get("instance_ips", {}).get("value", [])
            lb_endpoint = outputs.get("lb_endpoint", {}).get("value", "")
            network = outputs.get("network", {}).get("value", {})
            
            return {
                "instance_ips": instance_ips if isinstance(instance_ips, list) else [],
                "lb_endpoint": lb_endpoint if isinstance(lb_endpoint, str) else "",
                "network": network if isinstance(network, dict) else {},
            }
            
        except subprocess.CalledProcessError as e:
            # Return error details for debugging
            return {
                "error": "terraform apply failed",
                "stderr": e.stderr,
                "stdout": e.stdout if hasattr(e, 'stdout') else "",
            }
        except Exception as e:
            return {
                "error": f"terraform apply error: {str(e)}"
            }

    def destroy(self) -> Dict:
        """Destroy infrastructure for this workdir using terraform destroy."""
        use_mock = os.getenv("USE_MOCK_TERRAFORM", "true").lower() == "true"
        if use_mock or not self.tf_path:
            # Simulate destroy
            time.sleep(0.5)
            # Best-effort cleanup of workdir
            try:
                shutil.rmtree(self.workdir, ignore_errors=True)
            except Exception:
                pass
            return {"destroyed": True}
        try:
            # Ensure initialization
            subprocess.run(
                [self.tf_path, "init", "-input=false"],
                cwd=self.workdir,
                check=True,
                capture_output=True,
                text=True
            )
            # Destroy
            subprocess.run(
                [self.tf_path, "destroy", "-auto-approve"],
                cwd=self.workdir,
                check=True,
                capture_output=True,
                text=True
            )
            # Cleanup workdir
            try:
                shutil.rmtree(self.workdir, ignore_errors=True)
            except Exception:
                pass
            return {"destroyed": True}
        except subprocess.CalledProcessError as e:
            return {"error": "terraform destroy failed", "stderr": e.stderr}
        except Exception as e:
            return {"error": f"terraform destroy error: {str(e)}"}
